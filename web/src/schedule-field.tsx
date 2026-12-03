import { StyleSheet, Text, View } from 'react-native';
import { base, Field } from './ui';

export type ScheduleFieldProps = {
  kind: 'date' | 'time';
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
};

export function ScheduleField({ kind, label, value, onChange, disabled }: ScheduleFieldProps) {
  return <View style={styles.group}>
    <Text style={base.label}>{label}</Text>
    <Field accessibilityLabel={label} value={value} editable={!disabled} onChangeText={onChange}
      placeholder={kind === 'date' ? 'YYYY-MM-DD' : 'HH:MM'} maxLength={kind === 'date' ? 10 : 5} />
  </View>;
}

const styles = StyleSheet.create({
  group: { gap: 6, width: 238, maxWidth: '100%' },
});
