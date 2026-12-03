import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View, useWindowDimensions } from 'react-native';
import { post, request } from '../api';
import type { Mode } from '../api';
import { Badge, base, Button, colors, Field, Icon, Notice } from '../ui';

type Exposure = { total: string; under: string; over: string; hold: string; unquantified: number; excluded: number };
type Review = { job_id: string; text: string; status: 'draft' | 'approved' | 'rejected'; revision: number; updated_at: string };
type Group = {
  id: string; title: string; rank: number; owner: string; urgency: string; confidence: string; cause: string;
  building: string; meter_ids: string[]; floors: number[]; gateways: string[]; rules: string[];
  evidence: string; check: string; draft: string;
  flags: { id: string; meter_id: string; rule: string; severity: string; nights: number; message: string }[];
  baseline_sources: Record<string, string>;
  tonight: Exposure; subtotal: Exposure; review: Review;
};
type Report = {
  id: string; night: string; flags: number; meters: number; elapsed_ms: number;
  advice_status: 'live' | 'replay' | 'unavailable' | 'not_needed'; groups: Group[]; tonight: Exposure; subtotal: Exposure;
  tariff: { label: string; cooling_tariff_per_kwh: string }; assumptions: string[];
  usage: { model: string; tokens: number | null; estimated_usd: string | null } | null;
};
type Decision = 'edit' | 'approve' | 'reject';

const statusLabels = { draft: 'Draft', approved: 'Approved locally', rejected: 'Rejected' };
const adviceLabels = {
  replay: 'Replay · no API call', live: 'Live · Claude-assisted',
  unavailable: 'Template drafts · Claude unavailable', not_needed: 'No flags to assess',
};
const baselineLabels: Record<string, string> = {
  history_median: 'History median', registry_typical: 'Registry typical', unavailable: 'Unavailable',
};
const aed = new Intl.NumberFormat('en-AE', { style: 'currency', currency: 'AED' });
const reportDate = new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric', timeZone: 'UTC' });

function money(value: string) {
  return aed.format(Number(value));
}

function generatedWorkOrder(group: Group, night: string) {
  const date = reportDate.format(new Date(night));
  const team = group.owner === 'Developer' ? 'Developer team' : group.owner;
  const floorLabel = group.floors.length === 1 ? 'Floor' : 'Floors';
  const meterLabel = group.meter_ids.length === 1 ? 'meter' : 'meters';
  const { total, unquantified, excluded } = group.tonight;
  const billing = Number(total) === 0 && (unquantified || excluded)
    ? `Too little data to estimate the billing impact for ${date}.`
    : `${money(total)} for ${date}`;

  return [
    `- Team and timing — ${team} · ${group.urgency}`,
    `- Location — ${group.building} · ${floorLabel} ${group.floors.join(', ')}`,
    `- Meters — ${group.meter_ids.length} affected ${meterLabel} (${group.meter_ids.join(', ')})`,
    `- What to check — ${group.check}`,
    `- Why — ${group.evidence}`,
    `- Estimated billing impact — ${billing}`,
  ].join('\n');
}

export default function MorningTriage() {
  const compact = useWindowDimensions().width < 900;
  const [mode, setMode] = useState<Mode>('replay');
  const [report, setReport] = useState<Report | null>();
  const [selected, setSelected] = useState('');
  const [error, setError] = useState('');
  const [running, setRunning] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const group = report?.groups.find((item) => item.id === selected) ?? report?.groups[0];
  const drafts = report?.groups.filter((item) => item.review.status === 'draft').length;

  useEffect(() => {
    const controller = new AbortController();
    request<Report | null>('/triage/runs/latest', { signal: controller.signal }).then(setReport).catch((err) => {
      if (!controller.signal.aborted) {
        setReport(null);
        setError(err.message);
      }
    });
    return () => controller.abort();
  }, []);

  async function run() {
    setRunning(true);
    setError('');
    try {
      const result = await request<Report>('/triage/runs', post({ mode }));
      setReport(result);
      setSelected('');
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setRunning(false);
    }
  }

  async function review(item: Group, action: Decision, text?: string) {
    if (!report) return;
    setReviewing(true);
    setError('');
    try {
      const result = await request<Review>(`/triage/runs/${report.id}/work-orders/${item.id}`,
        { ...post({ action, revision: item.review.revision, text }), method: 'PATCH' });
      setReport((previous) => previous?.id === report.id ? {
        ...previous, groups: previous.groups.map((current) => current.id === item.id ? { ...current, review: result } : current),
      } : previous);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setReviewing(false);
    }
  }

  return (
    <ScrollView style={base.page} contentContainerStyle={styles.page}>
      <View style={[base.wrap, compact && base.wrapCompact, styles.content]}>
        <View style={styles.top}>
          <View style={styles.intro}>
            <Text accessibilityRole="header" style={[base.title, compact && base.titleCompact]}>Morning Triage</Text>
            <Text style={base.subtitle}>Review cooling meter flags and decide which work orders to approve.</Text>
          </View>
          <View style={styles.controls}>
            <View style={styles.modes} accessibilityLabel="Triage mode">
              {(['replay', 'live'] as const).map((option) => (
                <Pressable key={option} accessibilityRole="button" accessibilityLabel={`Triage ${option}`}
                  aria-pressed={option === mode} disabled={running || reviewing} onPress={() => setMode(option)}
                  style={[styles.mode, option === mode && styles.activeMode]}>
                  <Text style={[base.label, option === mode && styles.activeLabel]}>{option === 'live' ? 'Live' : 'Replay'}</Text>
                </Pressable>
              ))}
            </View>
            <Button icon="play-outline" disabled={running || reviewing || report === undefined} onPress={() => void run()}>
              {running ? 'Running…' : 'Run triage'}
            </Button>
          </View>
        </View>
        {error ? <Notice>{error}</Notice> : null}
        {running || report === undefined ? <View style={styles.busy}>
          <ActivityIndicator color={colors.accent} />
          <Text style={base.small} accessibilityLiveRegion="polite">{running ? 'Building the report…' : 'Loading report…'}</Text>
        </View> : null}
        {report === null && !running ? <View style={[base.card, styles.empty]}>
          <Icon name="stats-chart-outline" size={28} />
          <Text style={base.heading}>No reports yet</Text>
          <Text style={base.body}>Run triage on the supplied meter files or load another night from the terminal.</Text>
        </View> : null}
        {report ? <>
          <View style={styles.runMeta}>
            <Text style={styles.date}>{report.night}</Text>
            <Badge>{adviceLabels[report.advice_status]}</Badge>
            <Text style={base.small}>{(report.elapsed_ms / 1000).toFixed(2)} s</Text>
            {report.usage?.estimated_usd != null
              ? <Text style={base.small}>{report.usage.model} · estimated ${Number(report.usage.estimated_usd).toFixed(4)} USD</Text> : null}
          </View>
          <View style={styles.stats}>
            <Stat label="Estimated exposure tonight" value={money(report.tonight.total)} icon="cash-outline" />
            <Stat label="Subtotal across supported nights" value={money(report.subtotal.total)} icon="calendar-outline" />
            <Stat label="Flagged meters" value={`${report.meters}`} note={`${report.flags} flags`} icon="speedometer-outline" />
            <Stat label="Work orders awaiting review" value={`${drafts}`} note={`of ${report.groups.length} investigations`} icon="clipboard-outline" />
          </View>
          <View style={[base.card, styles.panel]}>
            <Text accessibilityRole="header" style={base.heading}>Billing exposure</Text>
            <ExposureDetails tonight={report.tonight} subtotal={report.subtotal} />
            <Text style={base.small}>Example tariff · {money(report.tariff.cooling_tariff_per_kwh)} per kWh</Text>
          </View>
          {group ? <View style={[styles.columns, compact && styles.stacked]}>
            <View style={[base.card, styles.list, compact && styles.mobileList]}>
              <Text accessibilityRole="header" style={[base.heading, styles.listTitle]}>Ranked investigations</Text>
              <ScrollView style={styles.rankingScroll} contentContainerStyle={styles.ranking} nestedScrollEnabled>
                {report.groups.map((item) => (
                  <Pressable key={item.id} accessibilityRole="button" aria-pressed={item.id === group.id}
                    accessibilityLabel={`Investigation ${item.rank}, ${item.title}`}
                    disabled={running || reviewing} onPress={() => setSelected(item.id)}
                    style={[styles.row, item.id === group.id && styles.activeRow]}>
                    <Text style={styles.rank}>{item.rank}</Text>
                    <View style={styles.rowCopy}>
                      <Text style={styles.rowTitle}>{item.title}</Text>
                      <Text style={base.small}>{item.owner} · {item.meter_ids.length} meter(s)</Text>
                    </View>
                    <View style={styles.rowRight}>
                      <Text style={styles.rowTitle}>{Number(item.tonight.total) === 0 &&
                        (item.tonight.unquantified || item.tonight.excluded) ? 'Unquantified' : money(item.tonight.total)}</Text>
                      <Text style={base.small}>{statusLabels[item.review.status]}</Text>
                    </View>
                  </Pressable>
                ))}
              </ScrollView>
            </View>
            <Investigation key={`${report.id}:${group.id}:${group.review.revision}`} group={group} night={report.night}
              compact={compact} disabled={running || reviewing} onReview={(action, value) => void review(group, action, value)} />
          </View> : <View style={[base.card, styles.panel]}><Text style={base.body}>No flags to investigate for this night.</Text></View>}
          <View style={[base.card, styles.panel]}>
            <Text accessibilityRole="header" style={base.heading}>Estimation assumptions</Text>
            {report.assumptions.map((note) => <Text key={note} style={base.small}>• {note}</Text>)}
          </View>
        </> : null}
      </View>
    </ScrollView>
  );
}

function Stat({ label, value, note, icon }: {
  label: string; value: string; note?: string; icon: Parameters<typeof Icon>[0]['name'];
}) {
  return <View style={[base.card, styles.stat]}>
    <View style={styles.statIcon}><Icon name={icon} size={20} /></View>
    <Text style={base.label}>{label}</Text>
    <Text style={styles.statValue}>{value}</Text>
    {note ? <Text style={base.small}>{note}</Text> : null}
  </View>;
}

function ExposureDetails({ tonight, subtotal, showTotal = false }: {
  tonight: Exposure; subtotal: Exposure; showTotal?: boolean;
}) {
  const amounts = [
    { id: 'under', name: 'Possible underbilling' },
    { id: 'over', name: 'Possible overbilling' },
    { id: 'hold', name: 'On hold or direction uncertain' },
  ] as const;
  return <View style={styles.breakdown}>
    {showTotal ? <View style={styles.amountRow}>
      <Text style={styles.rowTitle}>Quantified exposure</Text>
      <Text style={styles.rowTitle}>{money(tonight.total)} tonight</Text>
      <Text style={styles.rowTitle}>{money(subtotal.total)} subtotal</Text>
    </View> : null}
    {amounts.map(({ id, name }) => <View key={id} style={styles.amountRow}>
      <Text style={base.body}>{name}</Text>
      <Text style={base.small}>{money(tonight[id])} tonight</Text>
      <Text style={base.small}>{money(subtotal[id])} subtotal</Text>
    </View>)}
    <Text style={base.small}>{subtotal.unquantified} unquantified and {subtotal.excluded} excluded meter-night(s) across the streak history.</Text>
  </View>;
}

function WorkOrderBullets({ text }: { text: string }) {
  const lines = text.split(/\r?\n/).map((line) => line.trim().replace(/^[-•]\s+/, '')).filter(Boolean);
  return <View role="list" accessibilityLabel="Work order details" style={styles.orderList}>
    {lines.map((line, index) => {
      const separator = line.indexOf(' — ');
      return <View key={index} role="listitem" style={styles.orderBullet}>
        <Text aria-hidden style={styles.orderMarker}>•</Text>
        <Text style={[base.body, styles.orderCopy]}>
          {separator > 0 ? <Text style={styles.orderLabel}>{line.slice(0, separator)}</Text> : null}
          {separator > 0 ? line.slice(separator) : line}
        </Text>
      </View>;
    })}
  </View>;
}

function Investigation({ group, night, compact, disabled, onReview }: {
  group: Group; night: string; compact: boolean; disabled: boolean;
  onReview: (action: Decision, text?: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState('');
  const [showFlags, setShowFlags] = useState(false);
  const draft = group.review.status === 'draft';
  const orderText = group.review.text === group.draft ? generatedWorkOrder(group, night) : group.review.text;
  return <View style={[base.card, styles.investigation, styles.panel, compact && styles.mobileInvestigation]}>
    <View style={styles.detailHead}>
      <Text accessibilityRole="header" style={base.heading}>{group.title}</Text>
      <Badge urgent={group.urgency === 'Today'}>{group.urgency}</Badge>
    </View>
    <Text style={base.label}>{group.owner} · {group.confidence.toLowerCase()} confidence</Text>
    <Text style={base.body}>{group.evidence}</Text>
    <Text style={base.body}>{group.cause}</Text>
    <Text style={base.small}>Floors {group.floors.join(', ')} · Rules {group.rules.join(', ')}</Text>
    {group.gateways.length ? <Text style={base.small}>Gateways {group.gateways.join(', ')}</Text> : null}
    <Text style={base.small}>Meters {group.meter_ids.join(', ')}</Text>
    <ExposureDetails tonight={group.tonight} subtotal={group.subtotal} showTotal />
    <Button quiet icon={showFlags ? 'chevron-up-outline' : 'chevron-down-outline'}
      onPress={() => setShowFlags(!showFlags)}>{showFlags ? 'Hide flag evidence' : 'Show flag evidence'}</Button>
    {showFlags ? <View style={styles.flags}>
      {group.flags.map((flag) => <View key={flag.id} style={styles.flag}>
        <Text style={base.label}>{flag.id} · {flag.meter_id} · {flag.rule} · {flag.severity}</Text>
        <Text style={base.small}>{flag.message} · {flag.nights} night(s)</Text>
        {group.baseline_sources[flag.meter_id] ? <Text style={base.small}>
          Baseline: {baselineLabels[group.baseline_sources[flag.meter_id]]}
        </Text> : null}
      </View>)}
    </View> : null}
    <View style={styles.order}>
      <View style={styles.detailHead}>
        <Text accessibilityRole="header" style={base.heading}>Work order</Text>
        <Badge>{statusLabels[group.review.status]}</Badge>
      </View>
      {editing ? <Field accessibilityLabel="Work order text" value={text} onChangeText={setText}
        multiline editable={!disabled} style={styles.edit} maxLength={12000} />
        : <WorkOrderBullets text={orderText} />}
      <View style={styles.controls}>
        {editing ? <>
          <Button disabled={disabled || !text.trim()} onPress={() => onReview('edit', text)}>Save draft</Button>
          <Button quiet disabled={disabled} onPress={() => setEditing(false)}>Cancel</Button>
        </> : draft ? <>
          <Button icon="checkmark-outline" disabled={disabled} onPress={() => onReview('approve')}>Approve</Button>
          <Button quiet icon="create-outline" disabled={disabled} onPress={() => { setText(orderText); setEditing(true); }}>Edit</Button>
          <Button quiet icon="close-outline" disabled={disabled} onPress={() => onReview('reject')}>Reject</Button>
        </> : <Text style={base.small}>Decision recorded for this report.</Text>}
      </View>
    </View>
  </View>;
}

const styles = StyleSheet.create({
  page: { paddingVertical: 30 },
  content: { gap: 18 },
  top: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', gap: 14, alignItems: 'center' },
  intro: { flexGrow: 1, flexShrink: 1, minWidth: 210, gap: 2 },
  controls: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8 },
  modes: { flexDirection: 'row', padding: 4, borderRadius: 14, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.paper },
  mode: { paddingHorizontal: 12, paddingVertical: 8, borderRadius: 10 },
  activeMode: { backgroundColor: colors.green },
  activeLabel: { color: colors.dark },
  busy: { flexDirection: 'row', alignItems: 'center', gap: 8, padding: 8 },
  empty: { alignItems: 'center', gap: 7, paddingVertical: 48, paddingHorizontal: 20 },
  runMeta: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 10 },
  date: { fontWeight: '800', color: colors.dark, fontSize: 18 },
  stats: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  stat: { flexGrow: 1, flexBasis: 150, gap: 5, padding: 13 },
  statIcon: { width: 34, height: 32, justifyContent: 'center', alignItems: 'center', borderRadius: 9, backgroundColor: colors.green },
  statValue: { color: colors.ink, fontSize: 22, fontWeight: '800', fontVariant: ['tabular-nums'] },
  panel: { gap: 10, padding: 17 },
  breakdown: { gap: 5, padding: 10, borderRadius: 10, backgroundColor: colors.soft },
  amountRow: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 10 },
  columns: { flexDirection: 'row', gap: 13, alignItems: 'flex-start' },
  stacked: { flexDirection: 'column' },
  list: { width: '38%', minWidth: 330, paddingVertical: 10 },
  mobileList: { width: '100%', minWidth: 0 },
  listTitle: { padding: 11 },
  rankingScroll: { maxHeight: 480 },
  ranking: { paddingHorizontal: 8, gap: 3 },
  row: { flexDirection: 'row', alignItems: 'center', padding: 8, gap: 7, borderRadius: 9 },
  activeRow: { backgroundColor: colors.green },
  rank: { width: 22, color: colors.dark, fontSize: 12, fontWeight: '800' },
  rowCopy: { flex: 1, gap: 1 },
  rowTitle: { color: colors.ink, fontSize: 13, fontWeight: '800' },
  rowRight: { alignItems: 'flex-end', gap: 1 },
  investigation: { flexGrow: 1, flexBasis: 0, maxWidth: '100%', alignSelf: 'stretch' },
  mobileInvestigation: { flexGrow: 0, flexBasis: 'auto' },
  detailHead: { flexDirection: 'row', justifyContent: 'space-between', flexWrap: 'wrap', gap: 6, alignItems: 'center' },
  flags: { gap: 5 },
  flag: { padding: 7, borderBottomWidth: 1, borderBottomColor: colors.line },
  order: { padding: 13, gap: 9, borderRadius: 10, backgroundColor: colors.green },
  orderList: { gap: 5 },
  orderBullet: { flexDirection: 'row', alignItems: 'flex-start', gap: 8 },
  orderMarker: { ...base.body, color: colors.accent, fontWeight: '800' },
  orderCopy: { flex: 1, minWidth: 0 },
  orderLabel: { fontWeight: '800' },
  edit: { minHeight: 168, textAlignVertical: 'top' },
});
