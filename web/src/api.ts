export const API = process.env.EXPO_PUBLIC_API_URL ?? 'http://127.0.0.1:8765';
export const CHAT_KEY = 'chs.demo.chat.v1';

export type Mode = 'live' | 'replay';
export type TextModel = { id: string; label: string; provider: 'anthropic' | 'openai'; description: string };
export type SpeechModel = {
  id: string; label: string; provider: 'munsit' | 'shunya' | 'uplift' | 'openai' | 'none';
  description: string; languages: string[];
};
export type Attachment = { id: string; name: string; type: 'image' | 'voice' };
export type MessageAnalytics = {
  status: 'measured' | 'replay' | 'no_model_call';
  estimated_usd: string | null;
  tokens: number | null;
  audio_seconds: number | null;
  latency_ms: number | null;
};
export type Message = {
  id: string;
  role: 'customer' | 'assistant' | 'dispatcher';
  text: string;
  language: string;
  created_at: string;
  attachments: Attachment[];
  analytics?: MessageAnalytics;
  text_model?: string;
  stt_model?: string;
};
export type Chat = { id: string; sender: string; mode: Mode; messages: Message[]; pending_message_id: string | null };
export type ProgressStage =
  | 'accepted' | 'transcribing_voice' | 'reading_photo' | 'checking_request' | 'drafting_reply' | 'translating_reply';
export type Scenario = {
  id: string; title: string; sender: string; text: string; attachments: { name: string; url: string }[];
};
export type Demo = {
  mode: Mode;
  modes: Mode[];
  text_models?: TextModel[];
  default_text_model?: string | null;
  stt_models?: SpeechModel[];
  default_stt_model?: string | null;
  tts_models?: SpeechModel[];
  senders: { phone: string; label: string }[];
  scenarios: Scenario[];
};
export type Ticket = {
  id: string;
  conversation_id: string;
  visit_at: string | null;
  ticket: {
    customer_verified: boolean;
    contact_name: string | null;
    contact_phone: string;
    site_id: string | null;
    machine_serial: string | null;
    machine_type: string | null;
    issue_summary_en: string;
    error_codes: string[];
    urgency_suggested: string;
    urgency_reason: string;
    safety_concern: boolean;
    customer_language: string;
    customer_requested_time: string | null;
    missing_info: string[];
    duplicate_of: string | null;
    status: string;
    notes_for_dispatcher: string;
    attachments: { file: string; description_en?: string; transcript_en?: string | null }[];
  };
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function fetchResponse(path: string, options?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${API}${path}`, options);
  } catch (error) {
    if (options?.signal?.aborted) throw error;
    throw new ApiError(0, 'The local service desk API is unreachable. Start it with uv run chs serve.');
  }
  if (!response.ok) {
    const result = await response.json().catch(() => null);
    const message = typeof result?.detail === 'string' ? result.detail :
      response.status === 422 ? 'Check the fields and try again.' : `Request failed (${response.status}).`;
    throw new ApiError(response.status, message);
  }
  return response;
}

export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  return (await fetchResponse(path, options)).json();
}

export async function requestSpeech(path: string, model: string, signal: AbortSignal): Promise<Blob> {
  const response = await fetchResponse(path, { ...post({ model }), signal });
  return response.blob();
}

export async function streamChatTurn(
  path: string, form: FormData, onProgress: (stage: ProgressStage) => void,
): Promise<Chat> {
  const options = { method: 'POST', body: form };
  if (typeof TextDecoder === 'undefined') return request<Chat>(path, options);
  const response = await fetchResponse(path, { ...options, headers: { Accept: 'text/event-stream' } });
  if (!response.headers.get('content-type')?.startsWith('text/event-stream')) return response.json();
  if (!response.body?.getReader) return request<Chat>(path, options);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? '';
      for (const frame of frames) {
        const lines = frame.split(/\r?\n/);
        const event = lines.find((line) => line.startsWith('event:'))?.slice(6).trim();
        const data = lines.filter((line) => line.startsWith('data:')).map((line) => line.slice(5)).join('\n');
        if (event === 'progress') onProgress(JSON.parse(data).stage);
        if (event === 'complete') return JSON.parse(data);
        if (event === 'error') {
          const error = JSON.parse(data);
          throw new ApiError(error.status, error.detail);
        }
      }
      if (done) break;
    }
  } catch (error) {
    if (error instanceof ApiError) throw error;
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  throw new ApiError(0, 'The connection ended before the reply arrived. Retry send.');
}

export function post(body: object): RequestInit {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
}
