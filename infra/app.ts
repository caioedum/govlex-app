import * as cdk from 'aws-cdk-lib';
import * as cloudfront from 'aws-cdk-lib/aws-cloudfront';
import * as origins from 'aws-cdk-lib/aws-cloudfront-origins';
import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';
import * as gateway from 'aws-cdk-lib/aws-apigatewayv2';
import { HttpLambdaIntegration } from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as notification from 'aws-cdk-lib/aws-s3-notifications';
import * as deployment from 'aws-cdk-lib/aws-s3-deployment';
import { resolve } from 'node:path';

const app = new cdk.App();
const env = { account: process.env.CDK_DEFAULT_ACCOUNT, region: 'us-east-1' };
const assetBucket = `govlex-poderes-release-${env.account ?? '\${AWS::AccountId}'}-${env.region}`;
const release = new cdk.Stack(app, 'GovLexPoderesRelease', { env, synthesizer: new cdk.LegacyStackSynthesizer() });
new s3.Bucket(release, 'ReleaseAssets', {
  bucketName: assetBucket, blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL, enforceSSL: true,
  encryption: s3.BucketEncryption.S3_MANAGED,
});
const stack = new cdk.Stack(app, 'GovLexPoderes', {
  env, synthesizer: new cdk.CliCredentialsStackSynthesizer({ fileAssetsBucketName: assetBucket }),
});
const key = new cdk.CfnParameter(stack, 'DemoKey', {
  type: 'String', noEcho: true, minLength: 24,
  description: 'Chave compartilhada da demo (mínimo de 24 caracteres; não versionar).',
});
const model = new cdk.CfnParameter(stack, 'ModelId', {
  type: 'String', default: 'us.amazon.nova-pro-v1:0',
});
const docs = new s3.Bucket(stack, 'Documents', {
  blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL, enforceSSL: true, versioned: true,
  encryption: s3.BucketEncryption.S3_MANAGED,
  lifecycleRules: [{ expiration: cdk.Duration.days(2), noncurrentVersionExpiration: cdk.Duration.days(2) }],
});
const table = new dynamodb.Table(stack, 'Context', {
  partitionKey: { name: 'session', type: dynamodb.AttributeType.STRING },
  sortKey: { name: 'key', type: dynamodb.AttributeType.STRING },
  billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
  timeToLiveAttribute: 'expires',
});
const base = {
  runtime: lambda.Runtime.PYTHON_3_12,
  code: lambda.Code.fromAsset(resolve('dist/lambda')),
  memorySize: 512,
  environment: { DOCUMENTS_BUCKET: docs.bucketName, CONTEXT_TABLE: table.tableName, MODEL_ID: model.valueAsString },
};
const apiFn = new lambda.Function(stack, 'ApiFunction', {
  ...base, handler: 'backend.cloud.api', timeout: cdk.Duration.seconds(28),
  environment: { ...base.environment, DEMO_KEY: key.valueAsString },
});
const ingest = new lambda.Function(stack, 'IngestionFunction', {
  ...base, handler: 'backend.cloud.ingest', timeout: cdk.Duration.seconds(115),
  retryAttempts: 1,
});
for (const fn of [apiFn, ingest]) {
  table.grantReadWriteData(fn);
  fn.addToRolePolicy(new iam.PolicyStatement({
    actions: ['bedrock:InvokeModel'],
    resources: [
      stack.formatArn({ service: 'bedrock', resource: 'inference-profile', resourceName: '*' }),
      'arn:aws:bedrock:*::foundation-model/amazon.nova-*',
      'arn:aws:bedrock:*::foundation-model/anthropic.claude-*',
    ],
  }));
}
docs.grantReadWrite(apiFn);
docs.grantRead(ingest, 'incoming/*');
docs.grantWrite(ingest, 'review-text/*');
ingest.addToRolePolicy(new iam.PolicyStatement({
  actions: ['textract:StartDocumentTextDetection', 'textract:GetDocumentTextDetection'], resources: ['*'],
}));
docs.addEventNotification(s3.EventType.OBJECT_CREATED_PUT, new notification.LambdaDestination(ingest), {
  prefix: 'incoming/', suffix: '.pdf',
});

const integration = new HttpLambdaIntegration('Lambda', apiFn);
const api = new gateway.HttpApi(stack, 'ContextApi', { defaultIntegration: integration });
const stage = api.defaultStage!.node.defaultChild as gateway.CfnStage;
stage.defaultRouteSettings = { throttlingRateLimit: 8, throttlingBurstLimit: 15 };

const site = new s3.Bucket(stack, 'Site', { blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL, enforceSSL: true });
const distribution = new cloudfront.Distribution(stack, 'Web', {
  defaultRootObject: 'index.html',
  defaultBehavior: {
    origin: origins.S3BucketOrigin.withOriginAccessControl(site),
    viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
    responseHeadersPolicy: cloudfront.ResponseHeadersPolicy.SECURITY_HEADERS,
  },
  additionalBehaviors: {
    '/api/*': {
      origin: new origins.HttpOrigin(cdk.Fn.select(2, cdk.Fn.split('/', api.apiEndpoint))),
      viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
      allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
      cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
      originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
      responseHeadersPolicy: cloudfront.ResponseHeadersPolicy.SECURITY_HEADERS,
    },
  },
});
new deployment.BucketDeployment(stack, 'WebRelease', {
  sources: [deployment.Source.asset(resolve('dist/web'))],
  destinationBucket: site, distribution,
});
new cdk.CfnOutput(stack, 'SiteUrl', { value: `https://${distribution.distributionDomainName}` });
new cdk.CfnOutput(stack, 'ApiUrl', { value: `${api.apiEndpoint}/api` });
