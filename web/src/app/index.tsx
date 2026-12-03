import * as DocumentPicker from 'expo-document-picker';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { createElement, useEffect, useRef, useState } from 'react';
import type { ComponentRef } from 'react';
import {
  ActivityIndicator, Image, Platform, Pressable, ScrollView, StyleSheet, Text, View, useWindowDimensions,
} from 'react-native';
import { API, ApiError, CHAT_KEY, post, request, streamChatTurn } from '../api';
import type { Chat, Demo, Message, MessageAnalytics, Mode, ProgressStage, Scenario, SpeechModel, TextModel } from '../api';
import { ModelSelector } from '../model-selector';
import { SpeechPlayback } from '../speech-playback';
import { base, Button, colors, Dialog, Field, Icon, IconButton, Notice } from '../ui';
import type { IconName } from '../ui';

type DraftFile = { name: string; file?: File; url?: string };
type Pending = { id: string; text: string; files: DraftFile[]; createdAt: string; textModel?: string; sttModel?: string };
const emptyModels: TextModel[] = [];
const emptySpeechModels: SpeechModel[] = [];
const textOnly: SpeechModel = { id: 'none', label: 'Text only', provider: 'none', description: 'Written replies', languages: [] };
const dubaiMessageTime = new Intl.DateTimeFormat('en-AE', {
  timeZone: 'Asia/Dubai', hour: 'numeric', minute: '2-digit', hour12: true,
});

const scenarioNames: Record<string, string> = {
  S1: 'Dental clinic', S2: 'Bakery AC', S3: 'Cold room', S4: 'Compressor alarm',
  S5: 'Unknown sender', S6: 'Unclear voice note', S7: 'Gym AC',
};
const scenarioTypes: Record<string, string> = {
  S1: 'English · Text', S2: 'Arabic · Text', S3: 'Hindi · Voice and photo', S4: 'Urdu · Text and photo',
  S5: 'English · Text', S6: 'Voice', S7: 'Arabic · Voice',
};
const progressLabels: Record<ProgressStage, string> = {
  accepted: 'Message received',
  transcribing_voice: 'Transcribing voice note…',
  reading_photo: 'Reading equipment photo…',
  checking_request: 'Checking the request…',
  drafting_reply: 'Drafting a reply…',
  translating_reply: 'Translating the reply…',
};

export default function CustomerChat() {
  const { chat: requestedChat } = useLocalSearchParams<{ chat?: string }>();
  const router = useRouter();
  const { width, height } = useWindowDimensions();
  const compact = width < 880;
  const frameHeight = compact ? 610 : Math.max(625, Math.min(740, height - 253));
  const [demo, setDemo] = useState<Demo>();
  const [chat, setChat] = useState<Chat>();
  const [preferredMode, setPreferredMode] = useState<Mode>();
  const [preferredModel, setPreferredModel] = useState<string>();
  const [preferredStt, setPreferredStt] = useState<string>();
  const [preferredTts, setPreferredTts] = useState('none');
  const [sender, setSender] = useState('');
  const [showSenders, setShowSenders] = useState(false);
  const [scenario, setScenario] = useState('');
  const [draft, setDraft] = useState('');
  const [files, setFiles] = useState<DraftFile[]>([]);
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [progress, setProgress] = useState<ProgressStage>();
  const [error, setError] = useState('');
  const [sendError, setSendError] = useState('');
  const [pending, setPending] = useState<Pending | null>(null);
  const [dialog, setDialog] = useState<'info' | 'actions' | null>(null);
  const history = useRef<ComponentRef<typeof ScrollView>>(null);
  const page = useRef<ComponentRef<typeof ScrollView>>(null);
  const chatId = chat?.id;
  const pendingId = pending?.id;
  const mode = preferredMode ?? chat?.mode ?? demo?.mode;
  const models = demo?.text_models ?? emptyModels;
  const textModel = models.some((model) => model.id === preferredModel) ? preferredModel : demo?.default_text_model;
  const sttModels = demo?.stt_models ?? emptySpeechModels;
  const sttModel = sttModels.some((model) => model.id === preferredStt) ? preferredStt : demo?.default_stt_model;
  const ttsModels = demo?.tts_models ?? emptySpeechModels;
  const ttsModel = mode === 'live' ? ttsModels.find((model) => model.id === preferredTts) : undefined;

  useEffect(() => {
    const controller = new AbortController();
    request<Demo>('/demo/senders', { signal: controller.signal }).then(setDemo).catch((err) => {
      if (!controller.signal.aborted) setError(err.message);
    });
    const previous = requestedChat ?? (Platform.OS === 'web' ? sessionStorage.getItem(CHAT_KEY) : null);
    if (previous) {
      request<Chat>(`/conversations/${previous}`, { signal: controller.signal }).then((result) => {
        if (controller.signal.aborted) return;
        const id = result.pending_message_id;
        const saved = result.messages.find((message) => message.id === id);
        setPending(id ? {
          id, text: saved?.text ?? '', files: [], createdAt: saved?.created_at ?? new Date().toISOString(),
          textModel: saved?.text_model,
          sttModel: saved?.stt_model,
        } : null);
        setPreferredModel(result.messages.findLast((message) => Boolean(message.text_model))?.text_model);
        setPreferredStt(result.messages.findLast((message) => Boolean(message.stt_model))?.stt_model);
        setSendError('');
        setChat(result);
        setPreferredMode(result.mode);
        setSender(result.sender);
      }).catch((err) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 404) {
          if (Platform.OS === 'web') sessionStorage.removeItem(CHAT_KEY);
        } else setError(err.message);
      });
    }
    return () => controller.abort();
  }, [requestedChat]);

  useEffect(() => {
    if (!chatId) return;
    if (Platform.OS === 'web') sessionStorage.setItem(CHAT_KEY, chatId);
    if (sending) return;
    const controller = new AbortController();
    const interval = setInterval(() => {
      request<Chat>(`/conversations/${chatId}`, { signal: controller.signal }).then((result) => {
        if (controller.signal.aborted) return;
        setChat((current) => current?.id === chatId && current.messages.length < result.messages.length ? result : current);
        if (pendingId && result.pending_message_id !== pendingId && result.messages.some((message) => message.id === pendingId)) {
          setPending((current) => current?.id === pendingId ? null : current);
          setSendError('');
        }
      }).catch((err) => {
        if (!controller.signal.aborted && err instanceof ApiError && err.status === 404) {
          setChat((current) => current?.id === chatId ? undefined : current);
          setPending(null);
          setSendError('');
          if (Platform.OS === 'web') sessionStorage.removeItem(CHAT_KEY);
        }
      });
    }, 3000);
    return () => { controller.abort(); clearInterval(interval); };
  }, [chatId, pendingId, sending]);

  async function start(phone: string, sample?: Scenario, nextMode = mode, preserveDraft = false) {
    if (!phone.trim() || busy || sending) return;
    setBusy(true);
    setError('');
    try {
      const created = await request<Chat>('/conversations', post({ sender: phone, mode: nextMode }));
      if (Platform.OS === 'web') sessionStorage.setItem(CHAT_KEY, created.id);
      setPending(null);
      setSendError('');
      setChat(created);
      setPreferredMode(created.mode);
      setSender(created.sender);
      setScenario(sample?.id ?? '');
      if (!preserveDraft || !(draft.trim() || files.length)) {
        setDraft(sample?.text ?? '');
        setFiles(sample?.attachments ?? []);
      }
      setShowSenders(false);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function switchMode(next: Mode) {
    if (next === mode || busy || sending || pending) return;
    setError('');
    if (chat) {
      const sample = demo?.scenarios.find((item) => item.id === scenario);
      void start(chat.sender, sample, next, true);
    } else {
      setPreferredMode(next);
    }
  }

  async function attach() {
    try {
      const picked = await DocumentPicker.getDocumentAsync({
        type: ['image/*', 'audio/*', 'application/ogg'], multiple: true, base64: false,
      });
      if (!picked.canceled) {
        const browserFiles = picked.assets.flatMap((asset) => asset.file ? [{ name: asset.name, file: asset.file }] : []);
        if (browserFiles.length !== picked.assets.length) throw new Error('Open the simulator in a browser to upload files.');
        setFiles((previous) => [...previous, ...browserFiles].slice(0, 2));
      }
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function submit() {
    if (!chatId || sending || !(draft.trim() || files.length || pending)) return;
    const outgoing = pending ?? {
      id: crypto.randomUUID().replaceAll('-', ''), text: draft.trim(), files, createdAt: new Date().toISOString(),
      textModel: chat?.mode === 'live' ? textModel ?? undefined : undefined,
      sttModel: chat?.mode === 'live' && files.length ? sttModel ?? undefined : undefined,
    };
    setPending(outgoing);
    setDraft('');
    setFiles([]);
    setSending(true);
    setProgress(undefined);
    setError('');
    setSendError('');
    try {
      const uploads = await Promise.all(outgoing.files.map(async (item) => {
        if (item.file) return [item.name, item.file] as const;
        const response = await fetch(`${API}${item.url}`);
        if (!response.ok) throw new Error(`Couldn’t load ${item.name}.`);
        return [item.name, await response.blob()] as const;
      }));
      const form = new FormData();
      form.append('message_id', outgoing.id);
      form.append('text', outgoing.text);
      if (outgoing.textModel) form.append('text_model', outgoing.textModel);
      if (outgoing.sttModel) form.append('stt_model', outgoing.sttModel);
      for (const [name, upload] of uploads) form.append('attachments', upload, name);
      const updated = await streamChatTurn(`/conversations/${chatId}/messages`, form, setProgress);
      setChat(updated);
      setPending(null);
    } catch (err) {
      if (err instanceof ApiError && [413, 415, 422].includes(err.status)) {
        setPending(null);
        setDraft(outgoing.text);
        setFiles(outgoing.files);
      }
      setSendError((err as Error).message);
    } finally {
      setSending(false);
      setProgress(undefined);
    }
  }

  const locked = sending || pending !== null;
  const localMessage: Message | undefined = pending && !chat?.messages.some((message) => message.id === pending.id) ? {
    id: pending.id, role: 'customer', text: pending.text, language: 'und', created_at: pending.createdAt, attachments: [],
  } : undefined;
  const modeLabel = mode === 'live' ? 'Live provider mode' : 'Replay mode';

  function newChat() {
    setDialog(null);
    if (chat) {
      void start(chat.sender, undefined, mode, true);
    } else {
      setShowSenders(true);
      page.current?.scrollTo({ y: 0, animated: true });
    }
  }

  return (
    <ScrollView ref={page} style={base.page} contentContainerStyle={[styles.pageContent, compact && styles.pageCompact]}>
      <View style={[base.wrap, compact && base.wrapCompact]}>
        <View style={styles.pageHeading}>
          <View style={styles.intro}>
            <Text accessibilityRole="header" style={[base.title, compact && base.titleCompact]}>Customer chat</Text>
            <Text style={base.subtitle}>Report equipment issues and follow the service request.</Text>
          </View>
          {demo ? <View style={styles.modeSelector}>
            <View style={styles.modeControls}>
              {demo.modes.map((option) => {
                const active = option === mode;
                return <Pressable
                  key={option}
                  accessibilityRole="button"
                  accessibilityLabel={option === 'live' ? 'Live mode' : 'Replay mode'}
                  accessibilityState={{ selected: active, disabled: busy || locked }}
                  disabled={busy || locked}
                  onPress={() => switchMode(option)}
                  style={[styles.modeButton, active && styles.activeMode]}
                >
                  <Text style={[styles.modeText, active && styles.activeModeText]}>{option === 'live' ? 'Live' : 'Replay'}</Text>
                </Pressable>;
              })}
            </View>
            <View style={styles.modeStatus}>
              <View style={[styles.statusDot, mode !== 'live' && styles.replayDot]} />
              <Text style={styles.modeStatusText}>{modeLabel}</Text>
            </View>
          </View> : null}
        </View>
        {error ? <View style={styles.error}><Notice>{error}</Notice></View> : null}
        <View style={[styles.columns, compact && styles.stacked]}>
          <View style={[base.card, styles.sidebar, compact ? styles.mobileSidebar : { minHeight: frameHeight }]}>
            <View style={styles.sideHead}>
              <View style={styles.sectionIcon}><Icon name="layers-outline" size={22} /></View>
              <View style={styles.scenarioCopy}>
                <Text accessibilityRole="header" style={base.heading}>Test scenarios</Text>
                <Text style={base.small}>Choose a case to load its message and files.</Text>
              </View>
            </View>
            <View style={styles.scenarioList}>{demo?.scenarios.map((item) => (
              <Pressable key={item.id} accessibilityRole="button" accessibilityLabel={`${item.id} ${scenarioNames[item.id] ?? item.title}`}
                accessibilityState={{ selected: scenario === item.id, disabled: busy || sending }}
                disabled={busy || sending} onPress={() => void start(item.sender, item)}
                style={[styles.scenario, scenario === item.id && styles.selected]}>
                {scenario === item.id ? <View style={styles.selectionBar} /> : null}
                <View style={styles.scenarioId}><Text style={styles.scenarioIdText}>{item.id}</Text></View>
                <View style={styles.scenarioCopy}>
                  <Text style={styles.scenarioName}>{scenarioNames[item.id] ?? item.title}</Text>
                  <Text style={base.small}>{scenarioTypes[item.id] ?? item.title}</Text>
                </View>
                <Icon name="chevron-forward-outline" size={16} color={colors.muted} />
              </Pressable>
            ))}</View>
            <View style={styles.sideFoot}>
              <Button quiet full icon={showSenders ? 'remove-outline' : 'add-outline'}
                disabled={busy || sending} onPress={() => setShowSenders((open) => !open)}>
                {showSenders ? 'Hide sender list' : 'Choose another sender'}
              </Button>
              {showSenders ? <View style={styles.senderList}>
                {demo?.senders.map((entry) => (
                  <Pressable key={entry.phone} accessibilityRole="button" disabled={busy || sending}
                    onPress={() => void start(entry.phone)} style={styles.senderRow}>
                    <Text style={base.body}>{entry.label}</Text>
                    <Text style={base.small}>{entry.phone}</Text>
                  </Pressable>
                ))}
                <Field accessibilityLabel="Fictional sender number" placeholder="+971…" keyboardType="phone-pad"
                  value={sender} onChangeText={setSender} />
                <Button disabled={busy || sending || !sender.trim()} onPress={() => void start(sender)}>Start chat</Button>
              </View> : null}
            </View>
          </View>
          <View style={[base.card, styles.chat, { height: frameHeight }, compact && styles.mobileChat]}>
            <View style={[styles.chatHead, compact && styles.chatHeadCompact]}>
              <View style={styles.chatMark}><Text style={styles.chatMarkText}>CHS</Text></View>
              <View style={styles.scenarioCopy}>
                <Text style={[styles.chatTitle, compact && base.heading]}>Equipment support</Text>
                <Text style={base.small}>{chat ? `Simulated sender · ${chat.sender}` : 'Choose a scenario or a fictional sender'}</Text>
              </View>
              {busy ? <ActivityIndicator color={colors.accent} accessibilityLabel="Opening chat" /> : null}
              <View style={styles.chatActions}>
                <IconButton label="Chat information" icon="information-circle-outline" onPress={() => setDialog('info')} />
                <IconButton label="Chat actions" icon="ellipsis-vertical" onPress={() => setDialog('actions')} />
              </View>
            </View>
            <ScrollView ref={history} style={styles.history} contentContainerStyle={styles.historyContent} nestedScrollEnabled
              onContentSizeChange={() => history.current?.scrollToEnd({ animated: false })}>
              {chat && (chat.messages.length || localMessage) ? [
                ...chat.messages.map((message) => (
                  <ChatMessage key={message.id} chatId={chat.id} message={message} wide={width >= 1180} tts={ttsModel} />
                )),
                localMessage && <ChatMessage key={localMessage.id} chatId={chat.id} message={localMessage}
                  pendingFiles={pending?.files} wide={width >= 1180} />,
              ] : <View style={styles.empty}>
                <View style={styles.emptyIcon}><Icon name="chatbubble-ellipses-outline" size={25} /></View>
                <Text style={base.heading}>{chat ? 'Ready to send' : 'Start a conversation'}</Text>
                <Text style={[base.subtitle, styles.center]}>{chat
                  ? 'Send the loaded message or add your own details.'
                  : 'Pick a scenario to try the service desk with sample data.'}</Text>
              </View>}
              {sending ? <View style={[styles.bubble, styles.incoming, styles.sendProgress]}>
                <ActivityIndicator color={colors.accent} />
                <Text style={base.small} accessibilityLiveRegion="polite">
                  {(progress && progressLabels[progress]) || 'Sending message…'}
                </Text>
              </View> : sendError ? <Notice>{sendError}</Notice> : null}
            </ScrollView>
            <View style={styles.composer}>
              {files.length ? <View style={styles.files}>
                {files.map((file, i) => (
                  <Pressable key={`${file.name}-${i}`} accessibilityRole="button" accessibilityLabel={`Remove ${file.name}`}
                    disabled={locked} onPress={() => setFiles((previous) => previous.filter((_, index) => index !== i))}
                    style={styles.file}>
                    <Icon name="attach-outline" size={15} />
                    <Text style={base.small}>{file.name}</Text>
                    <Icon name="close-outline" size={15} />
                  </Pressable>
                ))}
              </View> : null}
              <Field accessibilityLabel="Message" placeholder="Describe the equipment issue…" multiline maxLength={6000}
                value={draft} onChangeText={setDraft} editable={Boolean(chat && !locked && !busy)}
                style={[styles.messageField, /[\u0600-\u06ff]/.test(draft) && styles.rtl]} />
              <View style={styles.composerActions}>
                <Button quiet icon="attach-outline" disabled={!chat || locked || busy || files.length >= 2}
                  onPress={() => void attach()}>Attach file</Button>
                <View style={styles.sendActions}>
                  <ModelSelector models={models} selectedId={pending?.textModel ?? textModel}
                    replay={mode === 'replay'} disabled={locked || busy || mode !== 'live'} onSelect={setPreferredModel} />
                  <ModelSelector title="Speech to text" menuLabel="Speech-to-text models" icon="mic-outline" speech
                    models={sttModels} selectedId={pending?.sttModel ?? sttModel}
                    replay={mode === 'replay'} disabled={locked || busy || mode !== 'live'} onSelect={setPreferredStt} />
                  <ModelSelector title="Text to speech" menuLabel="Text-to-speech models" icon="volume-medium-outline" speech
                    models={[textOnly, ...ttsModels]} selectedId={ttsModel?.id ?? textOnly.id}
                    replay={mode === 'replay'} disabled={busy || mode !== 'live' || !ttsModels.length} onSelect={setPreferredTts} />
                  <Button icon="send-outline" disabled={!chat || sending || busy || !(draft.trim() || files.length || pending)}
                    onPress={() => void submit()}>
                    {pending && !sending ? 'Retry send' : 'Send message'}
                  </Button>
                </View>
              </View>
            </View>
          </View>
        </View>
      </View>
      {dialog === 'info' ? <Dialog title="Chat information" close={() => setDialog(null)}>
        <View style={styles.infoRow}>
          <Text style={base.label}>Simulated sender</Text>
          <Text style={base.body}>{chat?.sender ?? 'Choose a scenario or a fictional sender'}</Text>
        </View>
        <View style={styles.infoRow}>
          <Text style={base.label}>Response mode</Text>
          <Text style={base.body}>{mode ? modeLabel : 'Loading modes…'}</Text>
        </View>
      </Dialog> : null}
      {dialog === 'actions' ? <Dialog title="Chat actions" close={() => setDialog(null)}>
        <Button quiet full icon="add-outline" disabled={busy || locked} onPress={newChat}>New chat</Button>
        <Button quiet full icon="layers-outline" onPress={() => { setDialog(null); router.push('/dispatcher'); }}>
          Open dispatcher queue
        </Button>
      </Dialog> : null}
    </ScrollView>
  );
}

function ChatMessage({ chatId, message, wide, pendingFiles, tts }: {
  chatId: string; message: Message; wide: boolean; pendingFiles?: DraftFile[]; tts?: SpeechModel;
}) {
  const outgoing = message.role === 'customer';
  const rtl = ['ar', 'ur', 'fa', 'he'].includes(message.language) ||
    (message.language === 'und' && /[\u0600-\u06ff]/.test(message.text));
  const timestamp = dubaiMessageTime.format(new Date(message.created_at));
  return (
    <View style={[styles.bubble, outgoing ? styles.outgoing : styles.incoming]}>
      <View style={[styles.avatar, outgoing && styles.customerAvatar]}>
        <Icon name={outgoing ? 'person-outline' : message.role === 'dispatcher' ? 'calendar-outline' : 'headset-outline'} size={21} />
      </View>
      <View style={styles.bubbleContent}>
        <View style={[styles.messageRow, wide && message.analytics?.status === 'measured' && styles.wideMessageRow]}>
          <View style={styles.messageMain}>
            <Text style={styles.messageBy}>{outgoing ? 'Customer' : message.role === 'dispatcher' ? 'Dispatcher' : 'Service desk'}</Text>
            {message.text ? <Text style={[base.body, rtl && styles.rtl]}>{message.text}</Text> : null}
            {!outgoing && tts && message.text ? <SpeechPlayback key={tts.id}
              chatId={chatId} messageId={message.id} language={message.language} model={tts} /> : null}
            {message.attachments.map((attachment) => {
              const source = `${API}/conversations/${chatId}/attachments/${attachment.id}`;
              return <View key={attachment.id} style={styles.media}>
                {attachment.type === 'image' ? <Image source={{ uri: source }} accessibilityLabel={attachment.name} style={styles.preview} /> :
                  Platform.OS === 'web' ? createElement('audio', {
                    'aria-label': attachment.name, controls: true, preload: 'none', src: source, style: { maxWidth: '100%', height: 36 },
                  }) : null}
                <Text style={base.small}>{attachment.name}</Text>
              </View>;
            })}
            {pendingFiles?.length ? <View style={styles.files}>
              {pendingFiles.map((file, index) => <View key={`${file.name}-${index}`} style={styles.file}>
                <Icon name="attach-outline" size={15} />
                <Text style={base.small}>{file.name}</Text>
              </View>)}
            </View> : null}
          </View>
          {message.analytics ? <AnalyticsCards analytics={message.analytics} wide={wide} /> : null}
        </View>
        <View style={styles.messageMeta}>
          <Text style={base.small} accessibilityLabel={`${timestamp} Dubai time`}>
            {timestamp}
          </Text>
          {outgoing && !pendingFiles ? <View accessibilityLabel="Saved to the simulated chat">
            <Icon name="checkmark-done-outline" size={16} />
          </View> : null}
        </View>
      </View>
    </View>
  );
}

const amountFormat = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', minimumFractionDigits: 4, maximumFractionDigits: 8,
});
const countFormat = new Intl.NumberFormat('en-US');
const durationFormat = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });

function AnalyticsCards({ analytics, wide }: { analytics: MessageAnalytics; wide: boolean }) {
  if (analytics.status !== 'measured') {
    return <Text style={base.small}>{analytics.status === 'replay' ? 'No live API usage' : 'No model call'}</Text>;
  }
  const duration = analytics.audio_seconds === null ? null : `${durationFormat.format(analytics.audio_seconds)} s`;
  const audioOnly = analytics.tokens === null && duration !== null;
  const cost = analytics.estimated_usd === null ? null : Number(analytics.estimated_usd);
  return <View style={[styles.analytics, wide && styles.wideAnalytics]}>
    <AnalyticsCard label="Amount" icon="server-outline" tone="amount"
      value={cost === null ? 'Unavailable' : cost > 0 && cost < 0.00000001 ? '<$0.00000001' : amountFormat.format(cost)}
      detail="Estimated API cost" />
    <AnalyticsCard label={audioOnly ? 'Audio duration' : 'Tokens used'}
      icon={audioOnly ? 'pulse-outline' : 'layers-outline'} tone="usage"
      value={audioOnly ? duration : analytics.tokens === null ? 'Unavailable' : countFormat.format(analytics.tokens)}
      detail={!audioOnly && duration ? `${duration} audio` : undefined} />
    <AnalyticsCard label="Latency" icon="flash-outline" tone="latency"
      value={analytics.latency_ms === null ? 'Unavailable' : `${countFormat.format(analytics.latency_ms)} ms`}
      detail="Provider call time" />
  </View>;
}

const analyticsInk = { amount: '#387713', usage: '#6240a5', latency: '#075fae' };

function AnalyticsCard({ label, value, icon, tone, detail }: {
  label: string; value: string; icon: IconName; tone: keyof typeof analyticsInk; detail?: string;
}) {
  return <View style={[styles.analyticsCard, styles[tone]]}>
    <Icon name={icon} size={19} color={analyticsInk[tone]} />
    <View style={styles.analyticsCopy}>
      <Text style={styles.analyticsLabel}>{label}</Text>
      <Text style={styles.analyticsValue}>{value}</Text>
      {detail ? <Text style={styles.analyticsDetail}>{detail}</Text> : null}
    </View>
  </View>;
}

const styles = StyleSheet.create({
  pageContent: { paddingTop: 35, paddingBottom: 30 },
  pageCompact: { paddingTop: 23 },
  pageHeading: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 13, marginBottom: 29 },
  intro: { flexGrow: 1, flexShrink: 1, minWidth: 215, gap: 3 },
  modeSelector: { gap: 6, alignItems: 'center' },
  modeControls: { flexDirection: 'row', gap: 4, borderWidth: 1, borderColor: '#d6e3da',
    backgroundColor: '#ffffffd6', padding: 4, borderRadius: 24 },
  modeButton: { paddingHorizontal: 15, paddingVertical: 8, borderRadius: 19, alignItems: 'center', minWidth: 67 },
  activeMode: { backgroundColor: colors.dark, backgroundImage: 'linear-gradient(145deg, #075538, #073424)' },
  modeText: { fontWeight: '700', fontSize: 13, color: colors.muted },
  activeModeText: { color: colors.paper },
  modeStatus: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  statusDot: { width: 7, height: 7, borderRadius: 5, backgroundColor: '#1d9b53' },
  replayDot: { backgroundColor: '#697875' },
  modeStatusText: { color: colors.dark, fontSize: 12, fontWeight: '700' },
  error: { marginBottom: 14 },
  columns: { flexDirection: 'row', alignItems: 'stretch', gap: 22 },
  stacked: { flexDirection: 'column' },
  sidebar: { width: '26%', minWidth: 270, maxWidth: 400, alignSelf: 'flex-start' },
  mobileSidebar: { width: '100%', minWidth: 0, maxWidth: '100%' },
  sideHead: { padding: 20, gap: 12, flexDirection: 'row', alignItems: 'flex-start' },
  sectionIcon: { width: 38, height: 38, borderRadius: 20, backgroundColor: colors.soft,
    alignItems: 'center', justifyContent: 'center' },
  scenarioList: { paddingHorizontal: 14 },
  scenario: { flexDirection: 'row', alignItems: 'center', borderTopWidth: 1, borderTopColor: '#e8eeea',
    paddingVertical: 9, paddingHorizontal: 11, gap: 13, minHeight: 66 },
  selected: { backgroundColor: colors.green, backgroundImage: 'linear-gradient(120deg, #edf7ef, #e3f2e9)',
    borderRadius: 11, borderTopColor: 'transparent' },
  selectionBar: { position: 'absolute', width: 4, top: 4, bottom: 4, left: 0, borderRadius: 4, backgroundColor: colors.accent },
  scenarioId: { width: 42, height: 40, backgroundColor: '#e7f3ea',
    borderRadius: 12, alignItems: 'center', justifyContent: 'center' },
  scenarioIdText: { fontWeight: '800', fontSize: 15, color: colors.dark },
  scenarioCopy: { flex: 1, minWidth: 0, gap: 2 },
  scenarioName: { color: colors.ink, fontSize: 16, fontWeight: '700' },
  sideFoot: { padding: 17, gap: 12, marginTop: 'auto' },
  senderList: { gap: 8 },
  senderRow: { padding: 8, backgroundColor: colors.soft, borderRadius: 6 },
  chat: { flex: 1, minWidth: 0, backgroundColor: '#f7f9f7',
    backgroundImage: 'linear-gradient(155deg, #f3f8f4, #f9fbfa 75%)' },
  mobileChat: { flex: undefined },
  chatHead: { flexDirection: 'row', alignItems: 'center', paddingVertical: 18, paddingHorizontal: 23, gap: 14,
    backgroundColor: '#ffffffed', borderBottomWidth: 1, borderBottomColor: colors.line },
  chatHeadCompact: { flexWrap: 'wrap', paddingHorizontal: 14, gap: 10 },
  chatActions: { flexDirection: 'row', gap: 8 },
  chatTitle: { color: colors.ink, fontWeight: '800', fontSize: 25, lineHeight: 31, letterSpacing: -0.65 },
  chatMark: { width: 58, height: 55, borderRadius: 16, backgroundColor: colors.dark,
    backgroundImage: 'linear-gradient(145deg, #095737, #073425)', alignItems: 'center', justifyContent: 'center' },
  chatMarkText: { color: '#eaf6ee', fontWeight: '800', fontSize: 17 },
  history: { flex: 1 },
  historyContent: { flexGrow: 1, padding: 20, gap: 16 },
  empty: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 12, gap: 8 },
  emptyIcon: { backgroundColor: colors.green, width: 52, height: 43, borderRadius: 14,
    borderBottomLeftRadius: 4, justifyContent: 'center', alignItems: 'center', marginBottom: 5 },
  center: { textAlign: 'center' },
  bubble: { width: '93%', minWidth: 0, padding: 13, borderRadius: 16, gap: 11, flexDirection: 'row' },
  outgoing: { alignSelf: 'flex-end', backgroundColor: '#e5f2e6' },
  incoming: { alignSelf: 'flex-start', backgroundColor: '#ffffffeb', borderWidth: 1,
    borderColor: colors.line, boxShadow: '0px 1px 3px #12331e07' },
  avatar: { width: 34, height: 34, borderRadius: 18, backgroundColor: '#eaf5ed',
    alignItems: 'center', justifyContent: 'center' },
  customerAvatar: { backgroundColor: '#d0e9d7' },
  bubbleContent: { flex: 1, minWidth: 0, gap: 3 },
  messageRow: { gap: 10 },
  wideMessageRow: { flexDirection: 'row', alignItems: 'flex-start', gap: 16 },
  messageMain: { flex: 1, minWidth: 0, gap: 4 },
  analytics: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  wideAnalytics: { flexShrink: 0, maxWidth: '61%', paddingLeft: 10, borderLeftWidth: 1, borderLeftColor: colors.line },
  analyticsCard: { flexDirection: 'row', alignItems: 'center', gap: 6, padding: 8, borderRadius: 10, minWidth: 106 },
  analyticsCopy: { gap: 2 },
  analyticsLabel: { color: colors.muted, fontSize: 11, fontWeight: '600' },
  analyticsValue: { color: colors.ink, fontSize: 14, fontWeight: '800', fontVariant: ['tabular-nums'] },
  analyticsDetail: { color: colors.muted, fontSize: 10 },
  amount: { backgroundColor: '#eff8ec' },
  usage: { backgroundColor: '#f2eefb' },
  latency: { backgroundColor: '#eaf4fc' },
  messageBy: { fontWeight: '800', fontSize: 15, color: colors.dark },
  messageMeta: { flexDirection: 'row', alignItems: 'center', gap: 5, alignSelf: 'flex-end' },
  rtl: { textAlign: 'right', writingDirection: 'rtl' },
  media: { maxWidth: '100%', gap: 4 },
  preview: { width: 240, maxWidth: '100%', height: 145, resizeMode: 'contain', backgroundColor: colors.soft, borderRadius: 7 },
  composer: { backgroundColor: '#ffffffef', borderTopWidth: 1, borderTopColor: colors.line,
    borderTopLeftRadius: 15, borderTopRightRadius: 15, padding: 17, gap: 12 },
  messageField: { minHeight: 61, maxHeight: 120, textAlignVertical: 'top' },
  composerActions: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, justifyContent: 'space-between' },
  sendActions: { marginLeft: 'auto', maxWidth: '100%', flexDirection: 'row', flexWrap: 'wrap', gap: 8, justifyContent: 'flex-end' },
  sendProgress: { width: 'auto', maxWidth: '93%', alignItems: 'center', gap: 8 },
  files: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  file: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingVertical: 5, paddingHorizontal: 9,
    borderRadius: 8, backgroundColor: colors.soft, borderColor: colors.line, borderWidth: 1, maxWidth: '100%' },
  infoRow: { gap: 4 },
});
