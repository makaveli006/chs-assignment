import { useEffect, useRef, useState } from 'react';
import type { ComponentRef } from 'react';
import { Image, Modal, Platform, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import type { ImageSourcePropType } from 'react-native';
import type { SpeechModel, TextModel } from './api';
import { colors, Icon } from './ui';
import type { IconName } from './ui';

type Anchor = { x: number; y: number; height: number };
type ButtonRef = ComponentRef<typeof Pressable>;
type ModelOption = SpeechModel | TextModel;
const menuWidth = 245;
const margin = 10;
const logos: Partial<Record<ModelOption['provider'], ImageSourcePropType>> = {
  anthropic: require('../assets/claude-ai.svg'),
  munsit: require('../assets/munsit.png'),
  openai: require('../assets/openai.webp'),
  shunya: require('../assets/shunyalabs.ai.jpeg'),
  uplift: require('../assets/uplift.jpg'),
};

export function ModelSelector({ models, selectedId, replay, disabled, onSelect, title = 'Model',
  menuLabel = 'Text models', icon = 'layers-outline', speech = false }: {
  models: ModelOption[];
  selectedId?: string | null;
  replay: boolean;
  disabled: boolean;
  onSelect: (model: string) => void;
  title?: string;
  menuLabel?: string;
  icon?: IconName;
  speech?: boolean;
}) {
  const trigger = useRef<ButtonRef>(null);
  const options = useRef<(ButtonRef | null)[]>([]);
  const [anchor, setAnchor] = useState<Anchor>();
  const { width, height } = useWindowDimensions();
  const selectedIndex = models.findIndex((model) => model.id === selectedId);
  const selected = models[selectedIndex];
  const locked = replay || disabled || !models.length;
  const open = !locked && anchor !== undefined;
  const label = replay ? 'Replay' : selected?.label ?? selectedId ?? 'Unavailable';
  const panelWidth = Math.min(menuWidth, width - margin * 2);
  const panelHeight = Math.min(models.length * 56 + 12, height - 2 * margin);
  const left = Math.max(margin, Math.min(anchor?.x ?? margin, width - panelWidth - margin));
  const below = (anchor?.y ?? margin) + (anchor?.height ?? 0) + 6;
  const panelTop = below + panelHeight <= height - margin
    ? below : Math.max(margin, (anchor?.y ?? margin) - panelHeight - 6);

  function close() {
    setAnchor(undefined);
    if (Platform.OS === 'web') requestAnimationFrame(() => trigger.current?.focus());
  }

  useEffect(() => {
    if (!open || Platform.OS !== 'web') return;
    function moveFocus(event: KeyboardEvent) {
      const active = options.current.findIndex((option) => option === (document.activeElement as unknown as ButtonRef));
      const offset = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0;
      if (offset) {
        event.preventDefault();
        const next = active === -1 ? Math.max(selectedIndex, 0) : (active + offset + models.length) % models.length;
        options.current[next]?.focus();
      }
    }
    document.addEventListener('keydown', moveFocus);
    return () => document.removeEventListener('keydown', moveFocus);
  }, [models.length, open, selectedIndex]);

  return <>
    <Pressable ref={trigger} accessibilityRole="button" accessibilityLabel={`${title}, ${label}`}
      aria-haspopup="dialog" aria-expanded={open} disabled={locked}
      onPress={() => trigger.current?.measureInWindow((x, y, _width, height) => setAnchor({ x, y, height }))}
      style={({ pressed }) => [styles.trigger, speech && styles.speechTrigger, width < 600 && styles.compactTrigger, locked && styles.disabled,
        (pressed || open) && styles.activeTrigger]}>
      <ModelIcon provider={selected?.provider} icon={icon} />
      <View style={styles.triggerCopy}>
        <Text style={styles.label}>{title}</Text>
        <Text style={styles.name} numberOfLines={1}>{label}</Text>
      </View>
      <Icon name={open ? 'chevron-up-outline' : 'chevron-down-outline'} size={17} />
    </Pressable>
    {open ? <Modal transparent animationType="none" onRequestClose={close}
      onShow={() => { if (Platform.OS === 'web') requestAnimationFrame(() => options.current[Math.max(selectedIndex, 0)]?.focus()); }}>
      <View style={styles.overlay}>
        <Pressable style={StyleSheet.absoluteFill} onPress={close} tabIndex={-1} accessible={false} />
        <View role="dialog" accessibilityLabel={menuLabel} accessibilityViewIsModal
          style={[styles.menu, { left, top: panelTop, width: panelWidth }]}>
          <ScrollView style={{ maxHeight: panelHeight - 12 }} keyboardShouldPersistTaps="handled">
          <View role="radiogroup" accessibilityLabel={title}>
            {models.map((model, index) => (
              <Pressable key={model.id} ref={(node) => { options.current[index] = node; }}
                role="radio" aria-checked={selectedId === model.id}
                accessibilityLabel={`${model.label}, ${model.description}`}
                onPress={() => { onSelect(model.id); close(); }}
                style={({ pressed }) => [styles.option, (selectedId === model.id || pressed) && styles.highlight]}>
                <ModelIcon provider={model.provider} icon={icon} />
                <View style={styles.optionCopy}>
                  <Text style={styles.name} numberOfLines={1}>{model.label}</Text>
                  <Text style={styles.label}>{model.description}</Text>
                </View>
                {selectedId === model.id ? <Icon name="checkmark-outline" size={19} /> : null}
              </Pressable>
            ))}
          </View>
          </ScrollView>
        </View>
      </View>
    </Modal> : null}
  </>;
}

function ModelIcon({ provider, icon }: { provider?: ModelOption['provider']; icon: IconName }) {
  const logo = provider ? logos[provider] : undefined;
  return <View aria-hidden style={[styles.icon, provider === 'anthropic' && styles.claudeIcon]}>
    {logo ? <Image source={logo} style={styles.logo} resizeMode="contain" /> : <Icon name={icon} size={17} />}
  </View>;
}

const styles = StyleSheet.create({
  trigger: {
    width: 208, minHeight: 45, flexDirection: 'row', alignItems: 'center', gap: 8, padding: 6,
    borderRadius: 12, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.soft,
  },
  compactTrigger: { width: 148 },
  speechTrigger: { width: 188 },
  activeTrigger: { borderColor: colors.accent },
  disabled: { opacity: 0.65 },
  triggerCopy: { flex: 1, minWidth: 0, gap: 1, paddingLeft: 8, borderLeftWidth: 1, borderLeftColor: colors.line },
  icon: { width: 30, height: 30, borderRadius: 8, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.green },
  claudeIcon: { backgroundColor: '#fae8db' },
  logo: { width: 24, height: 24 },
  label: { fontSize: 11, color: colors.muted },
  name: { fontSize: 14, fontWeight: '800', color: colors.ink },
  overlay: { flex: 1 },
  menu: {
    position: 'absolute', padding: 5, borderWidth: 1, borderColor: colors.line,
    borderRadius: 14, backgroundColor: colors.paper, boxShadow: '0px 8px 18px #183c3029',
  },
  option: { minHeight: 56, padding: 6, borderRadius: 9, flexDirection: 'row', alignItems: 'center', gap: 8 },
  highlight: { backgroundColor: colors.green },
  optionCopy: { flex: 1, minWidth: 0, gap: 3 },
});
