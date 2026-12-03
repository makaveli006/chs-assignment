import { createElement, useEffect, useRef, useState } from 'react';
import { Platform, StyleSheet, Text, View } from 'react-native';
import { requestSpeech } from './api';
import type { SpeechModel } from './api';
import { base, Button, Notice } from './ui';

export function SpeechPlayback({ chatId, messageId, language, model }: {
  chatId: string; messageId: string; language: string; model: SpeechModel;
}) {
  const [url, setUrl] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const request = useRef<AbortController | null>(null);
  const clip = useRef('');

  useEffect(() => () => {
    request.current?.abort();
    if (clip.current) URL.revokeObjectURL(clip.current);
  }, []);

  async function play() {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError('');
    try {
      const result = await requestSpeech(`/conversations/${chatId}/messages/${messageId}/speech`, model.id, controller.signal);
      if (!controller.signal.aborted) {
        clip.current = URL.createObjectURL(result);
        setUrl(clip.current);
      }
    } catch (err) {
      if (!controller.signal.aborted) setError((err as Error).message);
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  if (Platform.OS !== 'web') return null;
  if (!model.languages.includes(language)) {
    return <Text style={base.small}>{model.label} doesn’t support this reply’s language.</Text>;
  }
  return <View style={styles.player}>
    {url ? <>
      {createElement('audio', {
        'aria-label': 'AI-generated voice reply', src: url, controls: true, autoPlay: true, preload: 'metadata',
        style: { width: 300, maxWidth: '100%' },
      })}
      <Text style={base.small}>AI-generated voice · {model.label}</Text>
    </> : <Button quiet icon="volume-medium-outline" disabled={loading} onPress={() => void play()}>
      {loading ? 'Generating voice…' : 'Play voice reply'}
    </Button>}
    {error ? <Notice>{error}</Notice> : null}
  </View>;
}

const styles = StyleSheet.create({ player: { alignItems: 'flex-start', gap: 4, marginTop: 6 } });
