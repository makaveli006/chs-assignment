import { Ionicons } from '@react-native-vector-icons/ionicons';
import type { ComponentProps, ReactNode } from 'react';
import { Modal, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import type { TextInputProps } from 'react-native';

export const colors = {
  canvas: '#f3f6f3', paper: '#ffffff', ink: '#0c201e', muted: '#4e5e60', line: '#dce5df',
  accent: '#0a5938', green: '#e4f3e9', dark: '#073d2a', soft: '#f4f7f5', error: '#8e3f2b',
};

export type IconName = ComponentProps<typeof Ionicons>['name'];

export function Icon({ name, size = 20, color = colors.accent }: { name: IconName; size?: number; color?: string }) {
  return <Ionicons name={name} size={size} color={color} aria-hidden accessible={false} />;
}

export function Button({ children, onPress, icon, quiet = false, disabled = false, full = false }: {
  children: string; onPress: () => void; icon?: IconName; quiet?: boolean; disabled?: boolean; full?: boolean;
}) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={children} accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
      style={({ pressed }) => [buttonStyles.base, quiet ? buttonStyles.quiet : buttonStyles.primary,
        full && buttonStyles.full, pressed && buttonStyles.hover, disabled && buttonStyles.disabled]}>
      {icon ? <Icon name={icon} size={19} color={quiet ? colors.dark : colors.paper} /> : null}
      <Text style={[buttonStyles.label, quiet && buttonStyles.quietLabel]}>{children}</Text>
    </Pressable>
  );
}

export function IconButton({ label, icon, onPress }: { label: string; icon: IconName; onPress: () => void }) {
  return <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress}
    style={({ pressed }) => [buttonStyles.icon, pressed && buttonStyles.hover]}>
    <Icon name={icon} color={colors.ink} />
  </Pressable>;
}

export function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  return <Modal transparent animationType="none" onRequestClose={close}>
    <View style={dialogStyles.layer}>
      <Pressable onPress={close} accessibilityRole="button" accessibilityLabel="Dismiss dialog"
        tabIndex={-1} style={dialogStyles.backdrop} />
      <View role="dialog" accessibilityLabel={title} accessibilityViewIsModal style={[base.card, dialogStyles.card]}>
        <View style={dialogStyles.header}>
          <Text accessibilityRole="header" style={base.heading}>{title}</Text>
          <IconButton label="Close dialog" icon="close-outline" onPress={close} />
        </View>
        {children}
      </View>
    </View>
  </Modal>;
}

export function Backdrop() {
  return <View aria-hidden style={backgroundStyles.layer}>
    <View style={backgroundStyles.upperSweep} />
    <View style={backgroundStyles.lowerSweep} />
  </View>;
}

export function Field(props: TextInputProps) {
  return <TextInput placeholderTextColor={colors.muted} {...props} style={[base.input, props.style]} />;
}

export function Notice({ children }: { children: string }) {
  return <Text accessibilityRole="alert" style={base.error}>{children}</Text>;
}

export function Badge({ children, urgent = false, icon }: { children: ReactNode; urgent?: boolean; icon?: IconName }) {
  return <View style={[base.badge, urgent && base.urgentBadge]}>
    {icon ? <Icon name={icon} size={14} color={urgent ? colors.error : colors.dark} /> : null}
    <Text style={[base.badgeText, urgent && base.urgentText]}>{children}</Text>
  </View>;
}

export const base = StyleSheet.create({
  page: { flex: 1 },
  wrap: { width: '100%', maxWidth: 1560, alignSelf: 'center', paddingHorizontal: 24 },
  wrapCompact: { paddingHorizontal: 16 },
  title: { fontSize: 44, lineHeight: 53, fontWeight: '800', letterSpacing: -1.75, color: colors.ink },
  titleCompact: { fontSize: 32, lineHeight: 40, letterSpacing: -1 },
  subtitle: { fontSize: 17, lineHeight: 24, color: colors.muted },
  heading: { fontWeight: '800', fontSize: 21, lineHeight: 26, color: colors.ink, letterSpacing: -0.4 },
  label: { fontWeight: '700', fontSize: 13, color: colors.muted },
  body: { color: colors.ink, fontSize: 15, lineHeight: 23 },
  small: { color: colors.muted, fontSize: 13, lineHeight: 19 },
  input: { color: colors.ink, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.paper,
    borderRadius: 11, paddingHorizontal: 15, paddingVertical: 12, fontSize: 15, minHeight: 46 },
  card: { backgroundColor: '#fffffffa', borderColor: colors.line, borderWidth: 1,
    borderRadius: 19, overflow: 'hidden', boxShadow: '0px 12px 30px #213f3010, 0px 2px 6px #213f3008' },
  error: { color: colors.error, fontSize: 13, lineHeight: 20, backgroundColor: '#fff1ec', padding: 11, borderRadius: 8 },
  badge: { alignSelf: 'flex-start', flexDirection: 'row', alignItems: 'center', gap: 6,
    backgroundColor: colors.green, borderRadius: 30, paddingHorizontal: 12, paddingVertical: 6 },
  badgeText: { color: colors.dark, fontSize: 13, fontWeight: '700' },
  urgentBadge: { backgroundColor: '#ffebe5' },
  urgentText: { color: colors.error },
});

const buttonStyles = StyleSheet.create({
  base: { minHeight: 46, borderRadius: 11, paddingHorizontal: 16, paddingVertical: 10, flexDirection: 'row', gap: 9,
    alignItems: 'center', justifyContent: 'center', alignSelf: 'flex-start' },
  primary: { backgroundColor: colors.dark, borderWidth: 1, borderColor: '#073525',
    backgroundImage: 'linear-gradient(145deg, #075638, #073623)', boxShadow: '0px 2px 5px #0a3d2a24' },
  quiet: { backgroundColor: colors.soft, borderWidth: 1, borderColor: '#d6e0db' },
  full: { alignSelf: 'stretch', justifyContent: 'flex-start' },
  icon: { minWidth: 44, minHeight: 44, borderRadius: 11, backgroundColor: '#ffffffd9',
    borderColor: '#d6e0db', borderWidth: 1, alignItems: 'center', justifyContent: 'center' },
  hover: { opacity: 0.82 },
  label: { color: colors.paper, fontWeight: '700', fontSize: 14 },
  quietLabel: { color: colors.ink },
  disabled: { opacity: 0.45 },
});

const backgroundStyles = StyleSheet.create({
  layer: { ...StyleSheet.absoluteFill, backgroundColor: colors.canvas, overflow: 'hidden', pointerEvents: 'none',
    backgroundImage: 'linear-gradient(150deg, #f8f9f7 4%, #f3f6f3 63%, #eaf1ec 100%)' },
  upperSweep: { position: 'absolute', top: -420, right: -170, width: '86%', height: 510, borderRadius: '50%',
    transform: [{ rotate: '14deg' }], backgroundColor: '#e9f1eb',
    backgroundImage: 'linear-gradient(110deg, #edf3ee, #e2eee5)' },
  lowerSweep: { position: 'absolute', bottom: -375, left: -355, width: 960, height: 555, borderRadius: '50%',
    transform: [{ rotate: '25deg' }], backgroundColor: '#e6efe8' },
});

const dialogStyles = StyleSheet.create({
  layer: { flex: 1, padding: 16, justifyContent: 'center', alignItems: 'center' },
  backdrop: { ...StyleSheet.absoluteFill, backgroundColor: '#0b2a20a0' },
  card: { width: '100%', maxWidth: 400, padding: 20, gap: 14, backgroundColor: colors.paper },
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
});
