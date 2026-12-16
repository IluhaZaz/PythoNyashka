import type { NyashkaApi } from './contract'
import { ApiError, request, requestAttachment, requestBlob } from './http'
import { tokenStore } from './tokens'
import type {
  AuthTokens,
  ChatMessages,
  ChatSummary,
  FeedFilters,
  FeedPage,
  Match,
  NotificationItem,
  Profile,
  ProfileCreateInput,
  ProfileUpdateInput,
  PublicProfile,
  SwipeDecision,
  SwipeResult,
} from './types'

function profileForm(input: ProfileCreateInput | ProfileUpdateInput): FormData {
  const form = new FormData()
  for (const [key, value] of Object.entries(input)) {
    if (value === undefined || value === null) continue
    if (key === 'tags') {
      // OpenAPI: style=form, explode=true — каждый тег отдельным полем.
      for (const tag of value as string[]) form.append('tags', tag)
    } else if (key === 'avatar') {
      form.append('avatar', value as File)
    } else {
      form.append(key, String(value))
    }
  }
  return form
}

const notImplemented = (what: string) =>
  new ApiError(501, `${what} ещё не реализован в BFF — включи VITE_USE_MOCKS=true`)

// GET /matches выдаёт следующую анкету записью Match (id + targetProfileId).
// Между feed() и swipe() держим соответствие target -> matchId: BFF принимает
// свайп именно по id мэтча, а лента оперирует id анкеты.
const matchByTarget = new Map<string, string>()

type PublicProfileData = Pick<Profile, 'id' | 'name' | 'surname' | 'age' | 'gender' | 'bio' | 'tags' | 'avatar'>

async function getPublicProfile(profileId: string): Promise<PublicProfile | null> {
  const data = await request<{ profile: PublicProfileData }>(`/profiles/${profileId}/public`).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
  })
  if (!data) return null
  return {
    ...data.profile,
    role: '',
    city: '',
    distanceKm: 0,
    online: false,
    lastSeen: '',
    matchScore: 0,
    avatar: data.profile.avatar ?? null,
    prompts: [],
    lookingFor: '',
  }
}

function feedQuery(filters: FeedFilters): string {
  const params = new URLSearchParams()
  params.set('age_min', String(filters.ageMin))
  params.set('age_max', String(filters.ageMax))
  if (filters.gender !== 'any') params.set('gender', filters.gender)
  for (const tag of filters.tags) params.append('tags', tag)
  return params.toString()
}

async function nextCandidate(filters: FeedFilters): Promise<FeedPage> {
  const match = await request<Match>(`/matches?${feedQuery(filters)}`).catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
  })
  const person = match ? await getPublicProfile(match.targetProfileId) : null
  if (!match || !person) return { candidates: [], total: 0, remaining: 0 }
  matchByTarget.set(person.id, match.id)
  return { candidates: [person], total: 1, remaining: 1 }
}

async function swipeCandidate(profileId: string, decision: SwipeDecision): Promise<SwipeResult> {
  const matchId = matchByTarget.get(profileId)
  if (!matchId) throw new ApiError(404, 'Мэтч не найден — обнови ленту')
  await request<void>(`/matches/${matchId}/swipe`, { method: 'POST', json: decision })
  matchByTarget.delete(profileId)
  return { decision, matched: false, match: null, chatId: null }
}

export const liveApi: NyashkaApi = {
  mode: 'live',

  async login(email, password) {
    const tokens = await request<AuthTokens>('/auth/login', {
      method: 'POST',
      json: { email, password },
      auth: false,
    })
    tokenStore.set(tokens)
    return tokens
  },

  register(input) {
    return request<{ id: string }>('/profiles', {
      method: 'POST',
      form: profileForm(input),
      auth: false,
    })
  },

  async logout() {
    const refresh_token = tokenStore.refresh()
    try {
      if (refresh_token) {
        await request<void>('/auth/logout', { method: 'POST', json: { refresh_token } })
      }
    } finally {
      tokenStore.clear()
    }
  },

  async changePassword(oldPassword, newPassword) {
    await request<void>('/auth/password/change', {
      method: 'POST',
      json: { old_password: oldPassword, new_password: newPassword },
    })
    tokenStore.clear()
  },

  requestPasswordReset(email) {
    return request<void>('/auth/password/forgot', {
      method: 'POST',
      json: { email },
      auth: false,
    })
  },

  confirmPasswordReset(email, code, newPassword) {
    return request<void>('/auth/password/reset/confirm', {
      method: 'POST',
      json: { email, code, new_password: newPassword },
      auth: false,
    })
  },

  async getProfile() {
    const data = await request<{ profile: Profile }>('/profiles')
    return data.profile
  },

  updateProfile(input) {
    return request<void>('/profiles', { method: 'PATCH', form: profileForm(input) })
  },

  mediaBlob(mediaId, signal) {
    return requestBlob(`/media/${mediaId}`, signal)
  },

  attachment(mediaId, signal) {
    return requestAttachment('/media/' + mediaId, signal)
  },

  async notifications(limit, offset) {
    const data = await request<{ notifications: NotificationItem[] }>(
      `/notifications?limit=${limit}&offset=${offset}`,
    )
    return data.notifications
  },

  markNotificationRead(id) {
    return request<void>(`/notifications/${id}/read`, { method: 'POST' })
  },

  feed(filters: FeedFilters) {
    return nextCandidate(filters)
  },

  swipe(profileId, decision) {
    return swipeCandidate(profileId, decision)
  },

  undoSwipe() {
    return Promise.reject(notImplemented('Отмена свайпа'))
  },

  publicProfile: getPublicProfile,

  currentMatch() {
    return request<Match>('/matches').catch((error: unknown) => {
      if (error instanceof ApiError && error.status === 404) return null
      throw error
    })
  },

  async matchHistory(limit, offset) {
    const data = await request<{ matches: Match[] }>(
      `/matches/history?limit=${limit}&offset=${offset}`,
    )
    return data.matches ?? []
  },

  answerMatch(matchId, decision: SwipeDecision) {
    return request<void>(`/matches/${matchId}/swipe`, { method: 'POST', json: decision })
  },

  async chats() {
    const data = await request<{
      chatIds: string[]
      chats?: { id: string; contactId: string | null }[]
    }>('/chats')
    const contacts = new Map(data.chats?.map(({ id, contactId }) => [id, contactId]))
    return (data.chatIds ?? []).map<ChatSummary>((id) => ({
      id,
      contactId: contacts.get(id) ?? null,
      contact: null,
      lastMessage: null,
      unread: 0,
    }))
  },

  createChat(contactIds) {
    return request<{ id: string }>('/chats', { method: 'POST', json: { contactIds } })
  },

  async messages(chatId, limit, offset) {
    const data = await request<ChatMessages>(
      `/chats/${chatId}/messages?limit=${limit}&offset=${offset}`,
    )
    // Chat Service возвращает от новых к старым; UI рисует сверху вниз.
    return { chatId: data.chatId, messages: [...data.messages].reverse() }
  },

  sendMessage(chatId, text, media) {
    const form = new FormData()
    form.append('text', text)
    for (const file of media) form.append('media', file)
    return request<void>(`/chats/${chatId}/message`, { method: 'POST', form })
  },
}
