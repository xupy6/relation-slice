import {
  Bot,
  BrainCircuit,
  CalendarDays,
  Clock3,
  Database,
  History,
  MessageCircle,
  Mic,
  Phone,
  PhoneOff,
  Send,
  Square,
  Sparkles,
  Trash2,
  UploadCloud,
  UserRound,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react'
import { type ChangeEvent, type DragEvent, type FormEvent, useEffect, useRef, useState } from 'react'

import { GlassButton, GlassCard, LoadingIndicator } from '../components'
import type { ChatPlatform, CloneHistoryItem, CloneMessage, CloneProfile, CloneStatus, UploadSummary } from '../types'

type CloneHeatmapRange = 'day' | 'week' | 'month'

type CloneHeatmapTick = {
  label: string
  column?: number
  row?: number
}

type CloneHeatmapCell = {
  key: string
  label: string
  count: number
}

type ClonePageProps = {
  activePanel: 'upload' | 'chat'
  error: string | null
  files: File[]
  messages: CloneMessage[]
  messageCount: number
  profile: CloneProfile | null
  status: CloneStatus
  history: CloneHistoryItem[]
  uploadProgress: number
  voiceEnabled: boolean
  ragEnabled: boolean
  onClearFiles: () => void
  onClearHistory: () => void
  onDistill: () => void
  onFilesSelected: (files?: File[]) => void
  onSend: (message: string, options?: { speak?: boolean }) => Promise<void> | void
  summary: UploadSummary | null
  voiceId: string | null
  voiceStatus: string | null
  onCreateVoice: (audio: File, transcript: string, consent: boolean) => Promise<void>
  onDeleteVoice: () => Promise<void>
  onPlayMessage: (text: string) => void
  onStopVoice: () => void
  onSelectHistory: (item: CloneHistoryItem) => void
  onToggleVoice: () => void
  onToggleRag: () => void
}

const COPY = {
  eyebrow: '\u8d5b\u535a\u514b\u9686',
  title: 'TA\u6765\u4e86',
  intro:
    '\u5148\u5bfc\u5165\u804a\u5929\u8bb0\u5f55\uff0c\u7cfb\u7edf\u4f1a\u63d0\u53d6\u8bed\u6c14\u3001\u60c5\u7eea\u8282\u594f\u548c\u5e38\u7528\u8868\u8fbe\uff0c\u751f\u6210\u4e00\u4e2a AI \u6a21\u62df\u4eba\u683c\u3002',
  dropTitle: '\u628a\u804a\u5929\u8bb0\u5f55\u653e\u5230\u8fd9\u91cc',
  fileHint: '.json .csv .txt .zip .html .mht .xlsx .png .jpg .webp',
  selectFiles: '\u9009\u62e9\u6587\u4ef6',
  clearFiles: '\u6e05\u7a7a\u6587\u4ef6',
  distill: '\u5f00\u59cb\u514b\u9686\u84b8\u998f',
  profileTitle: '\u514b\u9686\u753b\u50cf',
  chatTitle: '\u5bf9\u8bdd\u5ba4',
  inputPlaceholder: '\u8ddf TA \u8bf4\u70b9\u4ec0\u4e48...',
  emptyChat: '\u84b8\u998f\u5b8c\u6210\u540e\uff0c\u4f60\u4eec\u7684\u5bf9\u8bdd\u4f1a\u51fa\u73b0\u5728\u8fd9\u91cc\u3002',
  idle: '\u5f85\u5bfc\u5165',
  ready: '\u6587\u4ef6\u5df2\u5c31\u7eea',
  uploading: '\u4e0a\u4f20\u4e2d',
  distilling: '\u84b8\u998f\u4e2d...',
  chatting: '\u56de\u590d\u4e2d...',
  fileCount: '\u6587\u4ef6\u6570',
  messageCount: '\u6d88\u606f\u6570',
  noProfile: '\u8fd8\u6ca1\u6709\u751f\u6210\u753b\u50cf',
  simulationNote: '\u8fd9\u662f AI \u6a21\u62df\u5bf9\u8bdd\uff0c\u4e0d\u4ee3\u8868\u771f\u4eba\u672c\u4eba\u3002',
  historyTitle: '\u514b\u9686\u5386\u53f2',
  emptyHistory: '\u84b8\u998f\u5b8c\u6210\u540e\uff0c\u514b\u9686\u5bf9\u8bdd\u4f1a\u4fdd\u5b58\u5728\u8fd9\u91cc\u3002',
  clearHistory: '\u6e05\u7a7a',
  voiceOn: '克隆声音已开启',
  voiceOff: '克隆声音',
  ragOn: 'RAG 增强已开启',
  ragOff: 'RAG 增强',
  heatmap: '聊天频率',
  heatmapEmpty: '开始对话后，这里会显示聊天频率。',
}

Object.assign(COPY, {
  voiceOn: '克隆声音已开启',
  voiceOff: '克隆声音',
  ragOn: 'RAG 增强已开启',
  ragOff: 'RAG 增强',
  heatmap: '聊天频率',
  heatmapEmpty: '开始对话后，这里会显示聊天频率。',
})

function ClonePage({
  activePanel,
  error,
  files,
  messages,
  messageCount,
  profile,
  status,
  history,
  uploadProgress,
  voiceEnabled,
  ragEnabled,
  onClearFiles,
  onClearHistory,
  onDistill,
  onFilesSelected,
  onSend,
  onSelectHistory,
  onToggleVoice,
  onToggleRag,
  summary,
  voiceId,
  voiceStatus,
  onCreateVoice,
  onDeleteVoice,
  onPlayMessage,
  onStopVoice,
}: ClonePageProps) {
  const [isDragging, setIsDragging] = useState(false)
  const [draft, setDraft] = useState('')
  const [showHeatmap, setShowHeatmap] = useState(false)
  const [platform, setPlatform] = useState<ChatPlatform>('wechat')
  const [callActive, setCallActive] = useState(false)
  const [callState, setCallState] = useState('')
  const callActiveRef = useRef(false)
  const recognitionRef = useRef<{ stop: () => void; abort: () => void } | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)
  const isWorking = status === 'uploading' || status === 'distilling' || status === 'chatting'
  const statusLabel = getStatusLabel(status, files.length)
  const selectedFileLabel = getSelectedFileLabel(files)

  useEffect(() => {
    if (activePanel === 'chat' && profile && status !== 'uploading' && status !== 'distilling') {
      inputRef.current?.focus()
    }
  }, [activePanel, profile, status, messages.length])

  function handleInputChange(event: ChangeEvent<HTMLInputElement>) {
    onFilesSelected(Array.from(event.target.files ?? []))
    event.currentTarget.value = ''
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    if (!isWorking) {
      setIsDragging(true)
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setIsDragging(false)
    if (!isWorking) {
      onFilesSelected(Array.from(event.dataTransfer.files ?? []))
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const message = draft.trim()
    if (!message || !profile || status === 'chatting') {
      return
    }

    setDraft('')
    void onSend(message)
  }

  function listenOnce() {
    const SpeechRecognitionCtor =
      (window as unknown as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown }).SpeechRecognition ??
      (window as unknown as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition
    if (!SpeechRecognitionCtor) {
      setCallState('当前浏览器不支持语音识别（建议用 Chrome），语音通话不可用。')
      callActiveRef.current = false
      setCallActive(false)
      return
    }
    const recognition = new (SpeechRecognitionCtor as new () => {
      lang: string
      interimResults: boolean
      continuous: boolean
      onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null
      onerror: (() => void) | null
      onend: (() => void) | null
      start: () => void
      stop: () => void
      abort: () => void
    })()
    recognition.lang = 'zh-CN'
    recognition.interimResults = false
    recognition.continuous = false
    recognitionRef.current = recognition
    setCallState('正在听你说话...')
    recognition.onresult = (event) => {
      const transcript = event.results[0]?.[0]?.transcript?.trim()
      if (!transcript || !callActiveRef.current) {
        return
      }
      setCallState(`你说：${transcript}（TA 回复中，可点打断）`)
      void Promise.resolve(onSend(transcript, { speak: true })).then(() => {
        if (callActiveRef.current) {
          listenOnce()
        }
      })
    }
    recognition.onerror = () => {
      if (callActiveRef.current) {
        setCallState('没听清，再说一次...')
        window.setTimeout(() => callActiveRef.current && listenOnce(), 600)
      }
    }
    recognition.start()
  }

  function startCall() {
    if (!profile) {
      return
    }
    callActiveRef.current = true
    setCallActive(true)
    listenOnce()
  }

  function hangUp() {
    callActiveRef.current = false
    setCallActive(false)
    setCallState('')
    recognitionRef.current?.abort()
    recognitionRef.current = null
    onStopVoice()
  }

  function interruptCall() {
    onStopVoice()
    if (callActiveRef.current) {
      listenOnce()
    }
  }

  return (
    <section className={`grid w-full gap-6 xl:items-start ${activePanel === 'chat' ? 'xl:grid-cols-[380px_minmax(0,1fr)]' : ''}`}>
      <div className="space-y-6">
        {activePanel === 'upload' ? (
          <GlassCard className="apple-panel p-6 sm:p-8 lg:p-10">
            <div className="max-w-4xl space-y-4">
              <p className="text-sm font-medium text-[#007aff] dark:text-[#8fc2ff]">{COPY.eyebrow}</p>
              <h1 className="max-w-4xl text-4xl font-semibold leading-[1.08] text-[rgb(var(--text-primary))] sm:text-5xl">
                {COPY.title}
              </h1>
              <p className="max-w-3xl text-base leading-8 text-[rgb(var(--text-secondary))] sm:text-lg">{COPY.intro}</p>
            </div>

            <div className="mt-8 flex flex-wrap gap-2">
              {PLATFORM_OPTIONS.map((option) => (
                <button
                  key={option.key}
                  type="button"
                  className={platform === option.key ? 'chat-tool-button chat-tool-button-active px-4' : 'chat-tool-button px-4'}
                  onClick={() => setPlatform(option.key)}
                >
                  {option.label}
                </button>
              ))}
            </div>
            <ol className="mt-4 list-decimal space-y-1 pl-5 text-sm leading-6 text-[rgb(var(--text-secondary))]">
              {PLATFORM_TUTORIALS[platform].map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>

            <div
              className={`mt-6 rounded-[28px] border border-dashed p-6 backdrop-blur-2xl transition ${
                isDragging
                  ? 'border-[#007aff]/80 bg-[#007aff]/10'
                  : 'border-white/70 bg-white/[0.34] dark:border-white/[0.12] dark:bg-white/[0.06]'
              }`}
              onDragOver={handleDragOver}
              onDragLeave={() => setIsDragging(false)}
              onDrop={handleDrop}
            >
              <div className="flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex min-w-0 items-center gap-4">
                  <span className="grid h-14 w-14 flex-none place-items-center rounded-[20px] bg-white/60 text-[#007aff] shadow-soft dark:bg-white/10">
                    <BrainCircuit size={24} strokeWidth={1.8} />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-lg font-semibold text-[rgb(var(--text-primary))]" title={selectedFileLabel}>
                      {files.length ? selectedFileLabel : COPY.dropTitle}
                    </p>
                    <p className="mt-1 text-sm leading-6 text-[rgb(var(--text-muted))]">
                      {files.length ? `${files.length} files - ${COPY.fileHint}` : COPY.simulationNote}
                    </p>
                  </div>
                </div>

                <div className="flex flex-col gap-3 sm:flex-row">
                  <label className="glass-button inline-flex min-h-12 cursor-pointer items-center justify-center gap-2 px-5 py-3 text-sm font-semibold">
                    <UploadCloud size={17} strokeWidth={1.8} />
                    {COPY.selectFiles}
                    <input
                      className="sr-only"
                      type="file"
                      multiple
                      accept=".json,.jsonl,.csv,.txt,.zip,.html,.htm,.mht,.xlsx,.png,.jpg,.jpeg,.webp,.bmp"
                      disabled={isWorking}
                      onChange={handleInputChange}
                    />
                  </label>
                  <button
                    type="button"
                    className="inline-flex min-h-12 items-center justify-center gap-2 rounded-full bg-white/[0.32] px-5 text-sm font-medium text-[rgb(var(--text-secondary))] shadow-soft transition hover:bg-white/[0.5] hover:text-[#ff3b30] disabled:cursor-not-allowed disabled:opacity-40 dark:bg-white/[0.08]"
                    disabled={!files.length || isWorking}
                    onClick={onClearFiles}
                  >
                    <X size={16} strokeWidth={1.8} />
                    {COPY.clearFiles}
                  </button>
                </div>
              </div>

              <div className="mt-6 h-2 overflow-hidden rounded-full bg-white/45 dark:bg-white/10">
                <div
                  className="h-full rounded-full bg-[linear-gradient(90deg,#007aff,#5ac8fa,#34c759)] transition-all duration-300"
                  style={{ width: `${status === 'distilling' ? 100 : uploadProgress}%` }}
                />
              </div>
            </div>

            {summary ? (
              <div className="mt-5 rounded-[22px] border border-white/50 bg-white/[0.34] p-4 text-sm leading-6 text-[rgb(var(--text-secondary))] dark:border-white/10 dark:bg-white/[0.06]">
                <p className="font-semibold text-[rgb(var(--text-primary))]">
                  解析预览：共 {summary.total} 条消息
                  {summary.platform_guess !== 'generic' ? ` · 疑似 ${summary.platform_guess} 导出` : ''}
                </p>
                <p>
                  参与者：{summary.participants.map((item) => `${item.name}（${item.count}）`).join('、') || '未知'}
                </p>
                {summary.time_range ? (
                  <p>
                    时间范围：{summary.time_range.start.slice(0, 10)} 至 {summary.time_range.end.slice(0, 10)}
                  </p>
                ) : null}
                <p className="text-[rgb(var(--text-muted))]">确认无误后点下方按钮开始蒸馏；不对就清空文件重新选择。</p>
              </div>
            ) : null}

            {error ? (
              <div className="mt-5 rounded-[22px] border border-[#ff9f0a]/35 bg-[#ff9f0a]/12 p-4 text-sm leading-6 text-[rgb(var(--text-secondary))]">
                {error}
              </div>
            ) : null}

            <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <GlassButton
                className="primary-gradient-button inline-flex min-h-12 items-center justify-center gap-2 px-6 py-3 text-sm font-semibold"
                disabled={!files.length || isWorking}
                onClick={onDistill}
              >
                <Sparkles size={16} strokeWidth={1.8} />
                {summary ? '确认并开始蒸馏' : '解析聊天记录'}
              </GlassButton>
              <LoadingIndicator label={statusLabel} />
            </div>
          </GlassCard>
        ) : null}

        <GlassCard className="apple-panel p-6 sm:p-7">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <span className="grid h-10 w-10 place-items-center rounded-[16px] bg-white/55 text-[#5856d6] shadow-soft dark:bg-white/10">
                <Bot size={19} strokeWidth={1.8} />
              </span>
              <h2 className="text-lg font-semibold text-[rgb(var(--text-primary))]">{COPY.profileTitle}</h2>
            </div>
            <span className="rounded-full bg-white/[0.46] px-3 py-1 text-xs font-semibold text-[rgb(var(--text-muted))] shadow-soft dark:bg-white/[0.08]">
              {COPY.fileCount}: {files.length}
            </span>
          </div>

          {profile ? (
            <div className="mt-5 rounded-[24px] border border-white/50 bg-white/[0.34] p-5 shadow-soft dark:border-white/10 dark:bg-white/[0.06]">
              <p className="text-2xl font-semibold leading-tight">{profile.clone_name || profile.target_sender}</p>
              <p className="mt-3 text-sm leading-7 text-[rgb(var(--text-secondary))]">{profile.persona_summary}</p>
              <p className="mt-4 text-xs leading-5 text-[rgb(var(--text-muted))]">{COPY.simulationNote}</p>
            </div>
          ) : (
            <div className="mt-5 rounded-[24px] bg-white/[0.28] p-5 text-sm leading-7 text-[rgb(var(--text-muted))] dark:bg-white/[0.06]">
              {COPY.noProfile}
            </div>
          )}
        </GlassCard>

        <VoiceProfilePanel
          voiceId={voiceId}
          voiceStatus={voiceStatus}
          onCreateVoice={onCreateVoice}
          onDeleteVoice={onDeleteVoice}
        />

        <CloneHistoryPanel history={history} onClearHistory={onClearHistory} onSelectHistory={onSelectHistory} />
      </div>

      {activePanel === 'chat' ? (
      <GlassCard className="apple-panel chat-room-panel flex h-[calc(100vh-130px)] min-h-[620px] flex-col p-5 sm:p-6">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <span className="grid h-10 w-10 place-items-center rounded-[16px] bg-white/55 text-[#007aff] shadow-soft dark:bg-white/10">
              <MessageCircle size={19} strokeWidth={1.8} />
            </span>
            <div>
              <h2 className="text-lg font-semibold text-[rgb(var(--text-primary))]">{COPY.chatTitle}</h2>
              <p className="text-xs text-[rgb(var(--text-muted))]">
                {COPY.messageCount}: {messageCount}
              </p>
            </div>
          </div>
          <div className="relative flex items-center gap-2">
            <button
              type="button"
              className={ragEnabled ? 'chat-tool-button rag-toggle-button chat-tool-button-active' : 'chat-tool-button rag-toggle-button'}
              title={ragEnabled ? COPY.ragOn : COPY.ragOff}
              aria-label={ragEnabled ? COPY.ragOn : COPY.ragOff}
              onClick={onToggleRag}
            >
              <Database size={15} strokeWidth={1.8} />
              <span className="rag-toggle-dot" aria-hidden="true" />
            </button>
            <button
              type="button"
              className={voiceEnabled ? 'chat-tool-button chat-tool-button-active' : 'chat-tool-button'}
              title={voiceEnabled ? COPY.voiceOn : COPY.voiceOff}
              aria-label={voiceEnabled ? COPY.voiceOn : COPY.voiceOff}
              onClick={onToggleVoice}
            >
              {voiceEnabled ? <Volume2 size={16} strokeWidth={1.8} /> : <VolumeX size={16} strokeWidth={1.8} />}
            </button>
            <button
              type="button"
              className={callActive ? 'chat-tool-button chat-tool-button-active' : 'chat-tool-button'}
              title={callActive ? '挂断语音通话' : '语音通话'}
              aria-label={callActive ? '挂断语音通话' : '语音通话'}
              disabled={!profile}
              onClick={callActive ? hangUp : startCall}
            >
              {callActive ? <PhoneOff size={16} strokeWidth={1.8} /> : <Phone size={16} strokeWidth={1.8} />}
            </button>
            <button
              type="button"
              className={showHeatmap ? 'chat-tool-button chat-tool-button-active' : 'chat-tool-button'}
              title={COPY.heatmap}
              aria-label={COPY.heatmap}
              onClick={() => setShowHeatmap((current) => !current)}
            >
              <CalendarDays size={16} strokeWidth={1.8} />
            </button>
            {showHeatmap ? <HeatmapPanel messages={messages} onClose={() => setShowHeatmap(false)} /> : null}
          </div>
        </div>

        {callActive || callState ? (
          <div className="mt-4 flex items-center justify-between gap-3 rounded-[20px] bg-white/[0.32] px-4 py-3 text-sm text-[rgb(var(--text-secondary))] dark:bg-white/[0.06]">
            <span>{callState || '语音通话中'}</span>
            {callActive ? (
              <span className="flex gap-2">
                <button type="button" className="chat-tool-button px-3" onClick={interruptCall}>
                  打断
                </button>
                <button type="button" className="chat-tool-button px-3" onClick={hangUp}>
                  挂断
                </button>
              </span>
            ) : null}
          </div>
        ) : null}

        <div className="mt-5 flex-1 space-y-3 overflow-y-auto rounded-[26px] border border-white/45 bg-white/[0.24] p-4 dark:border-white/10 dark:bg-white/[0.04]">
          {messages.length ? (
            messages.map((item, index) => (
              <div key={`${item.role}-${index}`} className={`flex ${item.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                <div
                  className={`max-w-[82%] rounded-[24px] px-4 py-3 text-sm leading-6 shadow-soft ${
                    item.role === 'user'
                      ? 'bg-[#007aff] text-white'
                      : 'border border-white/50 bg-white/[0.56] text-[rgb(var(--text-primary))] dark:border-white/10 dark:bg-white/[0.1]'
                  }`}
                >
                  <div className="mb-1 flex items-center gap-2 text-xs opacity-75">
                    {item.role === 'user' ? <UserRound size={13} /> : <Bot size={13} />}
                    {item.role === 'user' ? 'You' : profile?.clone_name || 'Clone'}
                  </div>
                  {item.content}
                  {item.role === 'clone' ? (
                    <button
                      type="button"
                      className="mt-2 flex items-center gap-1 text-xs opacity-75 transition hover:opacity-100"
                      title="播放语音"
                      aria-label="播放语音"
                      onClick={() => onPlayMessage(item.content)}
                    >
                      <Volume2 size={13} /> 播放
                    </button>
                  ) : null}
                </div>
              </div>
            ))
          ) : (
            <div className="grid h-full min-h-[260px] place-items-center text-center text-sm leading-7 text-[rgb(var(--text-muted))]">
              {COPY.emptyChat}
            </div>
          )}
        </div>

        <form className="mt-4 flex gap-3" onSubmit={handleSubmit}>
          <input
            ref={inputRef}
            className="chat-input min-h-12 flex-1 rounded-full border border-white/60 bg-white/[0.52] px-5 text-sm text-[rgb(var(--text-primary))] shadow-soft outline-none transition placeholder:text-[rgb(var(--text-muted))] focus:border-[#007aff]/60 dark:border-white/10 dark:bg-white/[0.08]"
            disabled={!profile}
            placeholder={COPY.inputPlaceholder}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
          />
          <GlassButton
            className="primary-gradient-button send-gradient-button inline-flex min-h-12 w-12 items-center justify-center"
            disabled={!profile || status === 'chatting' || !draft.trim()}
            type="submit"
          >
            <Send size={17} strokeWidth={1.8} />
          </GlassButton>
        </form>

      </GlassCard>
      ) : null}
    </section>
  )
}


const PLATFORM_OPTIONS: { key: ChatPlatform; label: string }[] = [
  { key: 'wechat', label: '微信' },
  { key: 'qq', label: 'QQ' },
  { key: 'whatsapp', label: 'WhatsApp' },
  { key: 'generic', label: '通用文件' },
]

const PLATFORM_TUTORIALS: Record<ChatPlatform, string[]> = {
  wechat: [
    '先在手机微信把聊天记录迁移/备份到电脑（设置 → 通用 → 聊天记录迁移与备份），确保电脑端记录完整。',
    '在自己电脑上用 WeChatMsg/MemoTrace、WeFlow 等本地工具，导出某个会话为 JSON、CSV、TXT 或 HTML。',
    '把导出文件上传到这里。不要上传微信加密数据库（.db）和密钥，服务器无法也不应该解密。',
  ],
  qq: [
    '电脑登录 QQ/TIM，打开目标会话的消息管理器，按联系人/群聊和时间范围筛选。',
    '导出为 TXT、HTML 或 MHT（也支持 QQChatExporter 导出的 JSON）。',
    '把导出文件上传到这里，解析预览确认参与者无误后再蒸馏。',
  ],
  whatsapp: [
    '手机打开 WhatsApp 会话 → 点联系人名称或右上角菜单 → 更多 → 导出聊天。',
    '选「不含媒体」得到 .txt，或「包含媒体」得到 .zip，都可以直接上传。',
    '把文件传到电脑后上传到这里。',
  ],
  generic: [
    '支持 JSON/JSONL、CSV、TXT、ZIP、HTML/MHT、XLSX 和聊天截图。',
    '文本类文件需包含发送者、内容、时间三要素，表头中英文均可，编码支持 UTF-8 与 GBK。',
  ],
}

function VoiceProfilePanel({
  voiceId,
  voiceStatus,
  onCreateVoice,
  onDeleteVoice,
}: {
  voiceId: string | null
  voiceStatus: string | null
  onCreateVoice: (audio: File, transcript: string, consent: boolean) => Promise<void>
  onDeleteVoice: () => Promise<void>
}) {
  const [audioFile, setAudioFile] = useState<File | null>(null)
  const [transcript, setTranscript] = useState('')
  const [consent, setConsent] = useState(false)
  const [recording, setRecording] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])

  async function startRecording() {
    setLocalError(null)
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const recorder = new MediaRecorder(stream)
      chunksRef.current = []
      recorder.ondataavailable = (event) => {
        if (event.data.size) {
          chunksRef.current.push(event.data)
        }
      }
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop())
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' })
        setAudioFile(new File([blob], 'voice-reference.webm', { type: blob.type }))
        setRecording(false)
      }
      recorderRef.current = recorder
      recorder.start()
      setRecording(true)
    } catch {
      setLocalError('无法使用麦克风，请检查浏览器权限，或改用上传录音文件。')
    }
  }

  function stopRecording() {
    recorderRef.current?.stop()
  }

  async function handleCreate() {
    if (!audioFile) {
      setLocalError('请先上传或现场录一段 10-30 秒的清晰录音。')
      return
    }
    if (!transcript.trim()) {
      setLocalError('请填写录音里说的文字。')
      return
    }
    if (!consent) {
      setLocalError('请勾选授权确认。')
      return
    }
    setLocalError(null)
    await onCreateVoice(audioFile, transcript.trim(), consent)
  }

  return (
    <GlassCard className="apple-panel p-6 sm:p-7">
      <div className="flex items-center gap-3">
        <span className="grid h-10 w-10 place-items-center rounded-[16px] bg-white/55 text-[#007aff] shadow-soft dark:bg-white/10">
          <Mic size={19} strokeWidth={1.8} />
        </span>
        <div>
          <h2 className="text-lg font-semibold text-[rgb(var(--text-primary))]">克隆声音</h2>
          <p className="text-xs text-[rgb(var(--text-muted))]">
            {voiceId ? '已创建音色档案，对话回复可语音播放' : '上传或录一段 10-30 秒录音，克隆 TA 的声音'}
          </p>
        </div>
      </div>

      <div className="mt-5 space-y-3">
        <div className="flex flex-wrap gap-2">
          <label className="glass-button inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 px-4 py-2 text-sm font-semibold">
            <UploadCloud size={16} strokeWidth={1.8} />
            上传录音
            <input
              className="sr-only"
              type="file"
              accept="audio/*,.wav,.mp3,.m4a,.ogg,.webm,.flac"
              onChange={(event) => setAudioFile(event.target.files?.[0] ?? null)}
            />
          </label>
          <button
            type="button"
            className="chat-tool-button px-4"
            onClick={recording ? stopRecording : startRecording}
          >
            {recording ? <Square size={15} strokeWidth={1.8} /> : <Mic size={15} strokeWidth={1.8} />}
            {recording ? '停止录音' : '现场录音'}
          </button>
        </div>
        {audioFile ? (
          <p className="text-sm text-[rgb(var(--text-secondary))]">
            已选择：{audioFile.name}（{Math.max(1, Math.round(audioFile.size / 1024))}KB）
          </p>
        ) : null}
        <textarea
          className="w-full rounded-[20px] border border-white/60 bg-white/[0.52] px-4 py-3 text-sm text-[rgb(var(--text-primary))] shadow-soft outline-none placeholder:text-[rgb(var(--text-muted))] focus:border-[#007aff]/60 dark:border-white/10 dark:bg-white/[0.08]"
          rows={2}
          placeholder="录音里说的文字，例如：你好呀，今天过得怎么样？"
          value={transcript}
          onChange={(event) => setTranscript(event.target.value)}
        />
        <label className="flex items-start gap-2 text-sm leading-6 text-[rgb(var(--text-secondary))]">
          <input
            type="checkbox"
            className="mt-1"
            checked={consent}
            onChange={(event) => setConsent(event.target.checked)}
          />
          我确认已获得声音本人明确授权，仅用于本人的 AI 模拟对话，不冒充真人。
        </label>
        {localError ? <p className="text-sm text-[#ff9500]">{localError}</p> : null}
        {voiceStatus ? <p className="text-sm leading-6 text-[rgb(var(--text-secondary))]">{voiceStatus}</p> : null}
        <div className="flex flex-wrap gap-2">
          <GlassButton
            className="primary-gradient-button inline-flex min-h-11 items-center justify-center gap-2 px-5 py-2 text-sm font-semibold"
            onClick={handleCreate}
          >
            <Sparkles size={15} strokeWidth={1.8} />
            创建音色档案
          </GlassButton>
          {voiceId ? (
            <button type="button" className="chat-tool-button px-4" onClick={() => void onDeleteVoice()}>
              <Trash2 size={15} strokeWidth={1.8} /> 删除音色
            </button>
          ) : null}
        </div>
      </div>
    </GlassCard>
  )
}

function HeatmapPanel({ messages, onClose }: { messages: CloneMessage[]; onClose: () => void }) {
  const [range, setRange] = useState<CloneHeatmapRange>('day')
  const view = buildCloneHeatmapView(messages, range)
  const maxCount = Math.max(1, ...view.cells.map((cell) => cell.count))

  return (
    <div className="clone-heatmap-popover glass apple-panel">
      <div className="flex items-center justify-between gap-4">
        <div>
          <p className="text-xs font-medium text-[#007aff] dark:text-[#8fc2ff]">{COPY.heatmap}</p>
          <h3 className="mt-1 text-base font-semibold text-[rgb(var(--text-primary))]">{view.title}</h3>
        </div>
        <button type="button" className="chat-tool-button" aria-label="关闭" onClick={onClose}>
          <X size={16} strokeWidth={1.8} />
        </button>
      </div>

      <div className="heatmap-range-shell mt-4">
        {[
          { key: 'day', label: '日' },
          { key: 'week', label: '周' },
          { key: 'month', label: '月' },
        ].map((item) => (
          <button
            key={item.key}
            type="button"
            className={range === item.key ? 'heatmap-range-button heatmap-range-button-active' : 'heatmap-range-button'}
            onMouseEnter={() => setRange(item.key as CloneHeatmapRange)}
            onFocus={() => setRange(item.key as CloneHeatmapRange)}
          >
            {item.label}
          </button>
        ))}
      </div>

      {messages.length ? (
        <div className="clone-heatmap-scroll mt-5 pb-1">
          <div className="clone-heatmap-wrap">
            <div className="clone-heatmap-y-axis" style={{ gridTemplateRows: `repeat(${view.rows}, 12px)` }}>
              {view.yLabels.map((tick) => (
                <span key={`${tick.label}-${tick.row}`} style={{ gridRow: `${(tick.row ?? 0) + 1}` }}>
                  {tick.label}
                </span>
              ))}
            </div>
            <div>
              <div
                className="clone-heatmap-grid"
                style={{
                  gridTemplateRows: `repeat(${view.rows}, 12px)`,
                  gridTemplateColumns: `repeat(${view.columns}, 12px)`,
                }}
              >
                {view.cells.map((cell) => (
                  <span
                    key={cell.key}
                    className="heatmap-cell"
                    title={`${cell.label}: ${cell.count} messages`}
                    style={{ opacity: cell.count ? 0.34 + (cell.count / maxCount) * 0.66 : 0.16 }}
                  />
                ))}
              </div>
              <div className="clone-heatmap-x-axis" style={{ width: `${heatmapAxisWidth(view.columns)}px` }}>
                {view.xLabels.map((tick) => (
                  <span key={`${tick.label}-${tick.column}`} style={{ left: `${(tick.column ?? 0) * 17}px` }}>
                    {tick.label}
                  </span>
                ))}
              </div>
            </div>
          </div>
          <p className="clone-heatmap-note">{view.note}</p>
        </div>
      ) : (
        <p className="mt-5 rounded-[20px] bg-white/[0.28] p-4 text-sm leading-6 text-[rgb(var(--text-muted))] dark:bg-white/[0.06]">
          {COPY.heatmapEmpty}
        </p>
      )}
    </div>
  )
}

function buildCloneHeatmapView(messages: CloneMessage[], range: CloneHeatmapRange) {
  if (range === 'day') {
    const cells = buildHourlyCloneHeatmap(messages)
    return {
      title: '今天的对话节奏',
      note: '横轴是小时，颜色越深表示这一小时说得越多。',
      cells,
      columns: 24,
      rows: 1,
      xLabels: [
        { label: '00:00', column: 0 },
        { label: '06:00', column: 6 },
        { label: '12:00', column: 12 },
        { label: '18:00', column: 18 },
        { label: '23:00', column: 23 },
      ],
      yLabels: [{ label: '今日', row: 0 }],
    }
  }

  const days = range === 'week' ? 7 : 35
  const cells = buildDailyCloneHeatmap(messages, days)
  const columns = range === 'week' ? 7 : Math.ceil(cells.length / 7)

  return {
    title: range === 'week' ? '最近 7 天对话热力' : '最近 5 周对话热力',
    note: range === 'week' ? '横轴是日期，颜色越深表示当天消息越密集。' : '纵轴是星期，横轴按周展开。',
    cells,
    columns,
    rows: range === 'week' ? 1 : 7,
    xLabels: buildCloneHeatmapXLabels(cells, range, columns),
    yLabels: range === 'week' ? [{ label: '近7天', row: 0 }] : buildCloneHeatmapYLabels(),
  }
}

function buildHourlyCloneHeatmap(messages: CloneMessage[]): CloneHeatmapCell[] {
  const todayKey = dateKey(new Date())
  const counts = new Map<number, number>()
  for (const message of messages) {
    const date = new Date(message.createdAt ?? new Date().toISOString())
    if (Number.isNaN(date.getTime())) {
      continue
    }
    if (dateKey(date) !== todayKey) {
      continue
    }
    counts.set(date.getHours(), (counts.get(date.getHours()) ?? 0) + 1)
  }

  return Array.from({ length: 24 }, (_, hour) => ({
    key: `hour-${hour}`,
    label: `${todayKey} ${String(hour).padStart(2, '0')}:00`,
    count: counts.get(hour) ?? 0,
  }))
}

function buildDailyCloneHeatmap(messages: CloneMessage[], days: number): CloneHeatmapCell[] {
  const counts = new Map<string, number>()
  for (const message of messages) {
    const date = new Date(message.createdAt ?? new Date().toISOString())
    if (!Number.isNaN(date.getTime())) {
      const key = dateKey(date)
      counts.set(key, (counts.get(key) ?? 0) + 1)
    }
  }

  const today = new Date()
  return Array.from({ length: days }, (_, index) => {
    const date = new Date(today)
    date.setDate(today.getDate() - (days - 1 - index))
    const key = dateKey(date)
    return { key, label: key, count: counts.get(key) ?? 0 }
  })
}

function buildCloneHeatmapXLabels(cells: CloneHeatmapCell[], range: CloneHeatmapRange, columns: number): CloneHeatmapTick[] {
  if (range === 'week') {
    return [0, 3, 6].map((column) => ({ label: formatShortDate(cells[column]?.label ?? ''), column }))
  }

  return [0, Math.floor((columns - 1) / 2), columns - 1].map((column) => {
    const cell = cells[Math.min(cells.length - 1, column * 7)]
    return { label: formatShortDate(cell.label), column }
  })
}

function buildCloneHeatmapYLabels(): CloneHeatmapTick[] {
  return [
    { label: '一', row: 0 },
    { label: '三', row: 2 },
    { label: '五', row: 4 },
    { label: '日', row: 6 },
  ]
}

function heatmapAxisWidth(columns: number) {
  return Math.max(12, columns * 17 - 5)
}

function dateKey(date: Date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

function formatShortDate(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return value
  }

  return `${date.getMonth() + 1}/${date.getDate()}`
}

function CloneHistoryPanel({
  history,
  onClearHistory,
  onSelectHistory,
}: {
  history: CloneHistoryItem[]
  onClearHistory: () => void
  onSelectHistory: (item: CloneHistoryItem) => void
}) {
  return (
    <GlassCard className="apple-panel p-6 sm:p-7">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-[16px] bg-white/55 text-[#5856d6] shadow-soft dark:bg-white/10">
            <History size={19} strokeWidth={1.8} />
          </span>
          <h2 className="text-lg font-semibold text-[rgb(var(--text-primary))]">{COPY.historyTitle}</h2>
        </div>
        <button
          type="button"
          className="grid h-9 w-9 place-items-center rounded-full bg-white/[0.42] text-[rgb(var(--text-muted))] shadow-soft transition hover:bg-white/[0.62] hover:text-[#ff3b30] disabled:cursor-not-allowed disabled:opacity-40 dark:bg-white/[0.08]"
          aria-label={COPY.clearHistory}
          title={COPY.clearHistory}
          disabled={!history.length}
          onClick={onClearHistory}
        >
          <Trash2 size={17} strokeWidth={1.8} />
        </button>
      </div>

      <div className="mt-5 space-y-3">
        {history.length ? (
          history.slice(0, 5).map((item) => (
            <button
              key={item.id}
              type="button"
              className="w-full rounded-[20px] bg-white/[0.32] p-4 text-left transition hover:bg-white/[0.5] dark:bg-white/[0.06] dark:hover:bg-white/[0.1]"
              onClick={() => onSelectHistory(item)}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold text-[rgb(var(--text-primary))]">
                    {item.profile.clone_name || item.profile.target_sender || item.fileName}
                  </p>
                  <p className="mt-1 text-xs text-[rgb(var(--text-muted))]">
                    {item.messageCount} messages - {formatDate(item.createdAt)}
                  </p>
                </div>
                <span className="rounded-full bg-white/[0.45] px-3 py-1 text-xs font-semibold text-[#5856d6] dark:bg-white/[0.08]">
                  {item.messages.length}
                </span>
              </div>
            </button>
          ))
        ) : (
          <div className="rounded-[20px] bg-white/[0.28] p-4 dark:bg-white/[0.06]">
            <div className="flex items-start gap-3">
              <Clock3 className="mt-0.5 flex-none text-[#8e8e93]" size={18} strokeWidth={1.8} />
              <p className="text-sm leading-6 text-[rgb(var(--text-muted))]">{COPY.emptyHistory}</p>
            </div>
          </div>
        )}
      </div>
    </GlassCard>
  )
}

function getSelectedFileLabel(files: File[]) {
  if (!files.length) {
    return ''
  }

  if (files.length === 1) {
    return files[0].name
  }

  return `${files[0].name} + ${files.length - 1} files`
}

function getStatusLabel(status: CloneStatus, fileCount: number) {
  if (status === 'uploading') {
    return COPY.uploading
  }
  if (status === 'distilling') {
    return COPY.distilling
  }
  if (status === 'chatting') {
    return COPY.chatting
  }
  return fileCount ? COPY.ready : COPY.idle
}

function formatDate(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return value
  }

  return `${date.getMonth() + 1}/${date.getDate()} ${String(date.getHours()).padStart(2, '0')}:${String(
    date.getMinutes(),
  ).padStart(2, '0')}`
}

export default ClonePage
