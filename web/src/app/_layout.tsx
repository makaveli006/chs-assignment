import { Link, Slot, usePathname } from 'expo-router';
import { Image, Pressable, StyleSheet, Text, View, useWindowDimensions } from 'react-native';
import { Backdrop, base, colors, Icon } from '../ui';
import type { IconName } from '../ui';
import '../web.css';

const logo = require('../../assets/whatsapp.webp');

export default function Layout() {
  const pathname = usePathname();
  const compact = useWindowDimensions().width < 780;
  return (
    <View style={base.page}>
      <View style={styles.bar}>
        <View style={[base.wrap, styles.inner, compact && [base.wrapCompact, styles.compact]]}>
          <View style={styles.brand}>
            <Image source={logo} style={styles.logo} accessibilityIgnoresInvertColors />
            <View>
              <Text style={styles.name}>CHS Service Desk</Text>
              <Text style={styles.note}>WhatsApp simulation</Text>
            </View>
          </View>
          <View style={styles.tabs}>
            <NavLink href="/" active={pathname === '/'} label="Customer chat" icon="chatbox-ellipses-outline" />
            <NavLink href="/dispatcher" active={pathname === '/dispatcher'} label="Dispatcher queue" icon="layers-outline" />
            <NavLink href="/triage" active={pathname === '/triage'} label="Morning Triage" icon="stats-chart-outline" />
          </View>
        </View>
      </View>
      <View style={base.page}>
        <Backdrop />
        <Slot />
      </View>
    </View>
  );
}

function NavLink({ href, active, label, icon }: {
  href: '/' | '/dispatcher' | '/triage'; active: boolean; label: string; icon: IconName;
}) {
  return (
    <Link href={href} asChild>
      <Pressable accessibilityRole="link" accessibilityLabel={label} accessibilityState={{ selected: active }}
        style={StyleSheet.flatten([styles.tab, active && styles.active])}>
        <Icon name={icon} color={active ? colors.paper : colors.dark} size={20} />
        <Text style={[styles.tabText, active && styles.activeText]}>{label}</Text>
      </Pressable>
    </Link>
  );
}

const styles = StyleSheet.create({
  bar: { backgroundColor: colors.paper, borderBottomWidth: 1, borderBottomColor: colors.line,
    boxShadow: '0px 2px 10px #193c2c0b', zIndex: 1 },
  inner: { minHeight: 81, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 14 },
  compact: { flexWrap: 'wrap', paddingVertical: 12 },
  brand: { flexDirection: 'row', gap: 14, alignItems: 'center' },
  logo: { width: 46, height: 46, resizeMode: 'contain' },
  name: { fontSize: 21, fontWeight: '800', letterSpacing: -0.55, color: colors.ink },
  note: { fontSize: 14, color: colors.muted, marginTop: 2 },
  tabs: { flexDirection: 'row', flexWrap: 'wrap', gap: 9, maxWidth: '100%' },
  tab: { flexDirection: 'row', alignItems: 'center', gap: 9, minHeight: 46, borderRadius: 12,
    paddingHorizontal: 14, paddingVertical: 8, backgroundColor: colors.soft,
    borderWidth: 1, borderColor: '#d6e0db' },
  active: { backgroundColor: colors.dark, borderColor: '#063827',
    backgroundImage: 'linear-gradient(145deg, #075438, #073525)', boxShadow: '0px 2px 5px #0a3d2a22' },
  tabText: { fontSize: 14, fontWeight: '700', color: colors.ink },
  activeText: { color: colors.paper },
});
