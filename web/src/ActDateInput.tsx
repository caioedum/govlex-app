import { useState } from 'react';

export const displayDate = (value: string) => value.split('-').reverse().join('/');

export default function ActDateInput({ value, disabled, onChange }: {
  value: string; disabled: boolean; onChange: (value: string) => void;
}) {
  const [draft, setDraft] = useState<string>();
  return <input aria-label="Data do ato" type="text" inputMode="numeric" placeholder="dd/mm/aaaa"
    disabled={disabled} value={draft ?? displayDate(value)} onBlur={() => setDraft(undefined)}
    onChange={e => {
      const digits = e.target.value.replace(/\D/g, '').slice(0, 8);
      const parts = [digits.slice(0, 2), digits.slice(2, 4), digits.slice(4)].filter(Boolean);
      setDraft(parts.join('/'));
      if (digits.length !== 8 || parts[2] === '0000') return;
      const iso = parts.reverse().join('-');
      const parsed = new Date(iso + 'T00:00:00Z');
      if (Number.isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== iso) return;
      setDraft(undefined);
      if (iso !== value) onChange(iso);
    }} />;
}
