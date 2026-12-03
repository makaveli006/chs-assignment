import type { ScheduleFieldProps } from './schedule-field';
import { colors, Icon } from './ui';

export function ScheduleField({ kind, label, value, onChange, disabled }: ScheduleFieldProps) {
  return <label style={{ display: 'grid', gap: 6, width: 238, maxWidth: '100%',
    fontFamily: 'system-ui, sans-serif', cursor: 'pointer' }}>
    <span style={{ color: colors.muted, fontSize: 13, fontWeight: 700 }}>{label}</span>
    <span className="chs-schedule-control">
      <Icon name={kind === 'date' ? 'calendar-outline' : 'time-outline'} color={colors.muted} size={19} />
      <span aria-hidden style={{ flex: 1, color: value ? colors.ink : colors.muted, fontSize: 15 }}>
        {value || (kind === 'date' ? 'YYYY-MM-DD' : 'HH:MM')}
      </span>
      {kind === 'time' ? <Icon name="chevron-down-outline" size={16} color={colors.muted} /> : null}
      <input type={kind} lang="en-GB" aria-label={label} value={value} disabled={disabled}
        onChange={(event) => onChange(event.currentTarget.value)} />
    </span>
  </label>;
}
