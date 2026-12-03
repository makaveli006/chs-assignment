import { useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Platform, Pressable, ScrollView, StyleSheet, Text, View, useWindowDimensions } from 'react-native';
import { CHAT_KEY, post, request } from '../api';
import type { Ticket } from '../api';
import { ScheduleField } from '../schedule-field';
import { Badge, base, Button, colors, Icon, Notice } from '../ui';
import type { IconName } from '../ui';

const statuses: Record<string, string> = {
  needs_info: 'Needs information', pending_dispatcher_review: 'Awaiting review', escalated_to_human_now: 'Escalated',
};

export default function DispatcherQueue() {
  const compact = useWindowDimensions().width < 880;
  const router = useRouter();
  const [queue, setQueue] = useState<Ticket[]>();
  const [selected, setSelected] = useState('');
  const [error, setError] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const record = queue?.find((item) => item.id === selected) ?? queue?.[0];

  async function refresh() {
    setRefreshing(true);
    setError('');
    try {
      setQueue(await request<Ticket[]>('/dispatcher/tickets'));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setRefreshing(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    request<Ticket[]>('/dispatcher/tickets', { signal: controller.signal }).then(setQueue).catch((err) => {
      if (!controller.signal.aborted) setError(err.message);
    });
    return () => controller.abort();
  }, []);

  return (
    <ScrollView style={base.page} contentContainerStyle={[styles.pageContent, compact && styles.pageCompact]}>
      <View style={[base.wrap, compact && base.wrapCompact]}>
        <View style={styles.pageHeading}>
          <View style={styles.intro}>
            <Text accessibilityRole="header" style={[base.title, compact && base.titleCompact]}>Dispatcher queue</Text>
            <Text style={base.subtitle}>Review technician tickets and confirm service visits.</Text>
          </View>
          <Button quiet icon="refresh-outline" disabled={refreshing} onPress={() => void refresh()}>Refresh queue</Button>
        </View>
        {error ? <View style={styles.error}><Notice>{error}</Notice></View> : null}
        <View style={[styles.columns, compact && styles.stacked]}>
          <View style={[base.card, styles.list, compact && styles.mobileList]}>
            <View style={styles.listHeader}>
              <Text accessibilityRole="header" style={base.heading}>Tickets{queue ? ` · ${queue.length}` : ''}</Text>
              {refreshing || (!queue && !error) ? <ActivityIndicator color={colors.accent} accessibilityLabel="Loading tickets" /> : null}
            </View>
            {queue?.length === 0 ? <Text style={[base.subtitle, styles.emptyList]}>Tickets appear here when a customer sends a request.</Text> : null}
            {queue?.map((item) => (
              <Pressable key={item.id} accessibilityRole="button" accessibilityLabel={`Open ticket ${item.id}`}
                accessibilityState={{ selected: record?.id === item.id }} onPress={() => setSelected(item.id)}
                style={[styles.listItem, record?.id === item.id && styles.listItemActive]}>
                {record?.id === item.id ? <View style={styles.selectionBar} /> : null}
                <Text style={base.label}>{item.id}</Text>
                <Text style={styles.ticketName}>{item.ticket.contact_name ?? 'Unverified sender'}</Text>
                <Badge urgent={item.ticket.urgency_suggested === 'P1'}>
                  {item.ticket.urgency_suggested} · {item.visit_at ? 'Visit confirmed' : statuses[item.ticket.status]}
                </Badge>
              </Pressable>
            ))}
          </View>
          {record ? (
            <TicketDetail key={record.id} record={record} compact={compact}
              onUpdate={(updated) => setQueue((current) => current?.map((item) => item.id === updated.id ? updated : item))}
              openChat={() => {
                if (Platform.OS === 'web') {
                  sessionStorage.setItem(CHAT_KEY, record.conversation_id);
                  router.push('/');
                } else {
                  router.push({ pathname: '/', params: { chat: record.conversation_id } });
                }
              }} />
          ) : <View style={[base.card, styles.detail, styles.emptyDetail]}>
            <Text style={base.heading}>Ticket details</Text>
            <Text style={base.subtitle}>Select a ticket to review it here.</Text>
          </View>}
        </View>
      </View>
    </ScrollView>
  );
}

function TicketDetail({ record, onUpdate, openChat, compact }: {
  record: Ticket; onUpdate: (item: Ticket) => void; openChat: () => void; compact: boolean;
}) {
  const { ticket } = record;
  const [date, setDate] = useState('');
  const [time, setTime] = useState('');
  const [callback, setCallback] = useState(false);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const canConfirm = ticket.status !== 'needs_info' && Boolean(date && time)
    && (ticket.customer_verified || callback) && !saving;
  const requestedRtl = ['ar', 'ur', 'fa', 'he'].includes(ticket.customer_language);

  async function confirm() {
    if (!canConfirm) return;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date.trim()) || !/^\d{2}:\d{2}$/.test(time.trim())) {
      setError('Use YYYY-MM-DD for the date and HH:MM for the Dubai time.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      onUpdate(await request<Ticket>(`/dispatcher/tickets/${record.id}/confirm`,
        post({ visit_at: `${date.trim()}T${time.trim()}:00+04:00`, callback_completed: callback })));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <View style={[base.card, styles.detail]}>
      <View style={[styles.detailHeader, compact && styles.detailHeaderCompact]}>
        <View style={styles.intro}>
          <Text style={base.label}>{record.id}</Text>
          <Text accessibilityRole="header" style={[styles.detailTitle, compact && styles.detailTitleCompact]}>{ticket.machine_type ?? 'Service request'}</Text>
        </View>
        <Button quiet icon="chatbubble-ellipses-outline" onPress={openChat}>Open chat</Button>
      </View>
      <View style={styles.detailBody}>
        <View style={styles.badges}>
          <Badge urgent={ticket.urgency_suggested === 'P1'}>{ticket.urgency_suggested} · {statuses[ticket.status]}</Badge>
          <Badge urgent={!ticket.customer_verified} icon={ticket.customer_verified ? 'checkmark-done-outline' : 'call-outline'}>
            {ticket.customer_verified ? 'Verified sender' : 'Callback required'}
          </Badge>
          {ticket.safety_concern ? <Badge urgent>Safety concern</Badge> : null}
        </View>
        <Text style={base.body}>{ticket.issue_summary_en}</Text>
        <Text style={base.small}>{ticket.urgency_reason}</Text>
        <View style={styles.dataGrid}>
          <View style={styles.facts}>
            <Detail label="Contact" icon="person-outline" value={ticket.contact_name ?? ticket.contact_phone} fact />
            <Detail label="Phone" icon="call-outline" value={ticket.contact_phone} fact />
            <Detail label="Site" icon="location-outline" value={ticket.site_id ?? '—'} fact />
            <Detail label="Machine serial" icon="hardware-chip-outline" value={ticket.machine_serial ?? '—'} fact />
            <Detail label="Error codes" icon="warning-outline" value={ticket.error_codes.join(', ') || '—'} fact />
            <Detail label="Customer language" icon="globe-outline" value={ticket.customer_language.toUpperCase()} fact />
          </View>
          <View style={styles.requested}>
            <Detail label="Requested time" icon="calendar-outline" value={ticket.customer_requested_time ?? '—'} rtl={requestedRtl} fact />
          </View>
        </View>
        {ticket.duplicate_of ? <Detail label="Possible duplicate" icon="copy-outline" value={ticket.duplicate_of} /> : null}
        {ticket.missing_info.length ? <Detail label="Missing information" icon="help-circle-outline" value={ticket.missing_info.join(' · ')} /> : null}
        {ticket.notes_for_dispatcher ? <Detail label="Dispatcher notes" icon="document-text-outline" value={ticket.notes_for_dispatcher} /> : null}
        {ticket.attachments.length ? <View style={styles.attachmentList}>
          {ticket.attachments.map((item, index) => <Detail key={`${item.file}-${index}`} label={item.file} icon="attach-outline"
            value={item.transcript_en ?? item.description_en ?? 'Attachment'} />)}
        </View> : null}
      </View>
      <View style={styles.approval}>
        <View style={styles.approvalHeading}>
          <Icon name="calendar-outline" size={22} />
          <Text accessibilityRole="header" style={base.heading}>Visit confirmation</Text>
        </View>
        <View style={[styles.approvalForm, compact && styles.approvalFormCompact]}>
        {record.visit_at ? <Badge>Confirmed · {record.visit_at.slice(0, 16).replace('T', ' ')} Dubai time</Badge> :
          ticket.status === 'needs_info' ? <Text style={base.small}>Collect the missing details before confirming a visit.</Text> : <>
            <View style={styles.fields}>
              <ScheduleField kind="date" label="Visit date" value={date} onChange={setDate} disabled={saving} />
              <ScheduleField kind="time" label="Dubai time" value={time} onChange={setTime} disabled={saving} />
            </View>
            {!ticket.customer_verified ? <Pressable accessibilityRole="checkbox" accessibilityState={{ checked: callback }}
              onPress={() => setCallback((value) => !value)} style={styles.checkbox}>
              <Text style={styles.box}>{callback ? '✓' : '□'}</Text><Text style={base.body}>Callback completed</Text>
            </Pressable> : null}
            {error ? <Notice>{error}</Notice> : null}
            <Button icon="checkmark-outline" disabled={!canConfirm}
              onPress={() => void confirm()}>{saving ? 'Confirming…' : 'Confirm visit'}</Button>
          </>}
        </View>
      </View>
      <View style={styles.json}>
        <Button quiet icon="code-slash-outline"
          onPress={() => setExpanded((value) => !value)}>{expanded ? 'Hide ticket JSON' : 'View ticket JSON'}</Button>
        {expanded ? <Text selectable style={styles.code}>{JSON.stringify(ticket, null, 2)}</Text> : null}
      </View>
    </View>
  );
}

function Detail({ label, value, icon, rtl, fact }: {
  label: string; value: string; icon: IconName; rtl?: boolean; fact?: boolean;
}) {
  return <View style={[styles.item, fact && styles.fact]}>
    <Icon name={icon} size={20} color={fact ? colors.muted : colors.accent} />
    <View style={styles.itemCopy}>
      <Text style={fact ? base.label : styles.noteLabel}>{label}</Text>
      <Text style={[base.body, fact && styles.factValue, rtl && styles.rtl]}>{value}</Text>
    </View>
  </View>;
}

const styles = StyleSheet.create({
  pageContent: { paddingTop: 26, paddingBottom: 32 },
  pageCompact: { paddingTop: 23 },
  pageHeading: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 25 },
  intro: { flexGrow: 1, flexShrink: 1, minWidth: 180, gap: 3 },
  error: { marginBottom: 14 },
  columns: { flexDirection: 'row', alignItems: 'flex-start', gap: 20 },
  stacked: { flexDirection: 'column' },
  list: { width: '23%', maxWidth: 340, minWidth: 260 },
  mobileList: { width: '100%', maxWidth: '100%', minWidth: 0 },
  listHeader: { paddingHorizontal: 21, paddingVertical: 21, flexDirection: 'row', justifyContent: 'space-between' },
  listItem: { paddingVertical: 16, paddingHorizontal: 23, gap: 7, borderTopWidth: 1, borderTopColor: colors.line },
  listItemActive: { backgroundColor: colors.green, backgroundImage: 'linear-gradient(115deg, #e9f5ed, #e2f1e8)' },
  selectionBar: { position: 'absolute', width: 4, top: 5, bottom: 5, left: 0, borderRadius: 4, backgroundColor: colors.accent },
  ticketName: { fontSize: 18, fontWeight: '800', color: colors.ink },
  emptyList: { paddingHorizontal: 17, paddingBottom: 17 },
  detail: { flexGrow: 1, flexBasis: 0, alignSelf: 'stretch', minWidth: 0 },
  emptyDetail: { gap: 8, padding: 20 },
  detailHeader: { paddingHorizontal: 23, paddingTop: 19, paddingBottom: 13,
    flexDirection: 'row', alignItems: 'center', gap: 12 },
  detailHeaderCompact: { flexWrap: 'wrap', paddingHorizontal: 17 },
  detailTitle: { color: colors.ink, fontSize: 34, lineHeight: 40, fontWeight: '800', letterSpacing: -1.05 },
  detailTitleCompact: { fontSize: 27, lineHeight: 34 },
  detailBody: { paddingHorizontal: 23, paddingBottom: 21, gap: 10 },
  badges: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  dataGrid: { marginVertical: 5, borderRadius: 11, borderWidth: 1, borderColor: '#e3ebe5',
    backgroundColor: colors.soft, overflow: 'hidden' },
  facts: { paddingVertical: 12, flexDirection: 'row', flexWrap: 'wrap', rowGap: 12 },
  requested: { flexDirection: 'row', borderTopWidth: 1, borderTopColor: colors.line, paddingVertical: 9 },
  item: { flexDirection: 'row', alignItems: 'flex-start', gap: 9, minWidth: 0, maxWidth: '100%' },
  fact: { flexGrow: 1, flexBasis: 142, paddingHorizontal: 13 },
  itemCopy: { flex: 1, minWidth: 0, gap: 3 },
  factValue: { fontWeight: '700', fontSize: 14, lineHeight: 21 },
  noteLabel: { fontSize: 15, fontWeight: '800', color: colors.ink },
  attachmentList: { padding: 11, backgroundColor: colors.soft, borderRadius: 9, gap: 9 },
  rtl: { writingDirection: 'rtl', textAlign: 'right' },
  approval: { marginHorizontal: 23, paddingVertical: 15, gap: 9, borderTopWidth: 1, borderTopColor: colors.line },
  approvalHeading: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  approvalForm: { paddingLeft: 34, gap: 13 },
  approvalFormCompact: { paddingLeft: 0 },
  fields: { flexDirection: 'row', flexWrap: 'wrap', gap: 16 },
  checkbox: { flexDirection: 'row', alignItems: 'center', gap: 7, alignSelf: 'flex-start' },
  box: { fontSize: 18, fontWeight: '700', color: colors.accent },
  json: { borderTopWidth: 1, borderTopColor: colors.line, paddingVertical: 15, marginHorizontal: 23, gap: 12 },
  code: { padding: 12, borderRadius: 8, backgroundColor: colors.soft, color: colors.ink,
    fontFamily: 'monospace', fontSize: 12, lineHeight: 18 },
});
