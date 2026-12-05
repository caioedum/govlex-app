import { useId, useState } from 'react';

export const displayDate = (value: string) => value.split('-').reverse().join('/');

export function parseActDate(value: string) {
  const match = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(value);
  if (!match || match[3] === '0000') return;
  const iso = `${match[3]}-${match[2]}-${match[1]}`;
  const parsed = new Date(iso + 'T00:00:00Z');
  if (!Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === iso) return iso;
}

export default function ActDateInput({ value, disabled, onChange, onCommit }: {
  value: string; disabled: boolean; onChange: (value: string) => void; onCommit?: (iso: string) => void;
}) {
  const [validated, setValidated] = useState(false);
  const errorId = useId();
  const invalid = validated && !parseActDate(value);
  return <>
    <input aria-label="Data do ato" type="text" placeholder="dd/mm/aaaa"
      disabled={disabled} value={value} aria-invalid={invalid || undefined} aria-describedby={invalid ? errorId : undefined}
      onChange={e => { setValidated(false); onChange(e.target.value); }}
      onBlur={e => {
        setValidated(true);
        const iso = parseActDate(e.currentTarget.value);
        if (iso) onCommit?.(iso);
      }}
      onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
    {invalid && <small id={errorId} className="date-error" role="alert">Informe uma data válida no formato dd/mm/aaaa.</small>}
  </>;
}
