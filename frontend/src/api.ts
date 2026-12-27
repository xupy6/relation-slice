import axios, { AxiosError, type AxiosProgressEvent } from 'axios'

import type {
  ApiResponse,
  ChatMessage,
  CloneMessage,
  CloneProfile,
  FinalReport,
  UploadResponse,
  VoiceProfileResponse,
  VoiceSynthesisResponse,
} from './types'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? '',
  timeout: 180_000,
})

export async function uploadChatFile(file: File, onProgress?: (progress: number) => void) {
  const form = new FormData()
  form.append('file', file)

  const response = await api.post<ApiResponse<UploadResponse>>('/api/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: (event: AxiosProgressEvent) => {
      if (!event.total) {
        return
      }
      onProgress?.(Math.round((event.loaded / event.total) * 100))
    },
  })

  return unwrap(response.data)
}

export async function uploadChatFiles(files: File[], onProgress?: (progress: number) => void) {
  const form = new FormData()
  files.forEach((file) => form.append('files', file))

  const response = await api.post<ApiResponse<UploadResponse>>('/api/upload/batch', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: (event: AxiosProgressEvent) => {
      if (!event.total) {
        return
      }
      onProgress?.(Math.round((event.loaded / event.total) * 100))
    },
  })

  return unwrap(response.data)
}

export async function analyzeChat(chatMessages: ChatMessage[]) {
  const response = await api.post<ApiResponse<FinalReport>>('/api/analyze', {
    chat_messages: chatMessages,
  })

  return unwrap(response.data)
}

export async function distillClone(chatMessages: ChatMessage[]) {
  const response = await api.post<ApiResponse<CloneProfile>>('/api/clone/distill', {
    chat_messages: chatMessages,
  })

  return unwrap(response.data)
}

export async function chatWithClone(profile: CloneProfile, message: string, conversation: CloneMessage[], useRag = false) {
  const response = await api.post<ApiResponse<{ reply: string }>>('/api/clone/chat', {
    profile,
    message,
    conversation,
    use_rag: useRag,
  })

  return unwrap(response.data)
}

export async function createVoiceProfile(audio: File, transcript: string, consent: boolean) {
  const form = new FormData()
  form.append('audio', audio)
  form.append('transcript', transcript)
  form.append('consent', consent ? 'true' : 'false')

  const response = await api.post<ApiResponse<VoiceProfileResponse>>('/api/clone/voice/profile', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })

  return unwrap(response.data)
}

export async function deleteVoiceProfile(voiceId: string) {
  const response = await api.delete<ApiResponse<{ voice_id: string; deleted: boolean }>>(
    `/api/clone/voice/profile/${encodeURIComponent(voiceId)}`,
  )
  return unwrap(response.data)
}

/** 返回克隆语音的音频 Blob；服务未部署/无音色时返回 null，前端回退浏览器朗读。 */
export async function synthesizeCloneVoice(
  profile: CloneProfile,
  text: string,
  voiceId?: string,
): Promise<Blob | null> {
  const response = await api.post(
    '/api/clone/voice',
    { profile, text, voice_id: voiceId },
    { responseType: 'blob' },
  )
  const contentType = String(response.headers['content-type'] ?? '')
  if (contentType.includes('audio')) {
    return response.data as Blob
  }
  return null
}

export type { VoiceSynthesisResponse }

export function getApiErrorMessage(error: unknown) {
  if (axios.isAxiosError(error)) {
    return getAxiosErrorMessage(error)
  }

  return error instanceof Error ? error.message : 'Request failed.'
}

function unwrap<T>(payload: ApiResponse<T>) {
  if ('data' in payload) {
    return payload.data
  }

  throw new Error(payload.message)
}

function getAxiosErrorMessage(error: AxiosError<ApiResponse<unknown>>) {
  const payload = error.response?.data
  if (payload instanceof Blob) {
    return '请求失败，请稍后再试。'
  }
  if (payload && 'message' in payload) {
    return payload.message
  }

  if (error.code === 'ECONNABORTED') {
    return 'Request timed out.'
  }

  return error.message
}
