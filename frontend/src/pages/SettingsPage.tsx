import { useState } from 'react'
import type { FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError, api } from '@/api'
import { cn } from '@/lib/cn'
import { useAuth } from '@/state/auth'
import { useToast } from '@/state/toast'
import { Button } from '@/components/ui/Button'
import { SectionTitle } from '@/components/ui/Feedback'
import { PasswordField } from '@/components/ui/Field'

export function SettingsPage() {
  const { profile, logout } = useAuth()
  const { push } = useToast()
  const navigate = useNavigate()

  const [oldPassword, setOldPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)

  const changePassword = async (event: FormEvent) => {
    event.preventDefault()
    const next: Record<string, string> = {}
    if (!oldPassword) next.old_password = 'Введи текущий пароль'
    if (newPassword.length < 8) next.new_password = 'Минимум 8 символов'
    if (newPassword === oldPassword && newPassword) next.new_password = 'Новый пароль совпадает со старым'
    if (repeat !== newPassword) next.repeat = 'Пароли не совпадают'
    setErrors(next)
    if (Object.keys(next).length) return

    setBusy(true)
    try {
      await api.changePassword(oldPassword, newPassword)
      push({
        tone: 'mint',
        emoji: '🔒',
        title: 'Пароль изменён',
        text: 'Все сессии закрыты — войди с новым паролем.',
      })
      navigate('/login', { replace: true })
    } catch (error) {
      if (error instanceof ApiError) {
        setErrors(error.fieldErrors ?? {})
        push({ tone: 'coral', title: 'Не получилось', text: error.message })
      } else {
        push({ tone: 'coral', title: 'Сервер не ответил' })
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-3xl">
      <SectionTitle eyebrow="аккаунт" title="Настройки" />

      <div className="space-y-5">
        <section className="card p-6">
          <p className="panel-title mb-4">аккаунт</p>
          <dl className="grid gap-3 sm:grid-cols-2">
            {[
              { label: 'Почта', value: profile?.email ?? '—' },
              { label: 'Имя', value: `${profile?.name ?? ''} ${profile?.surname ?? ''}`.trim() || '—' },
              { label: 'ID профиля', value: profile?.id ?? '—', mono: true },
              { label: 'Тегов в анкете', value: String(profile?.tags.length ?? 0) },
            ].map((row) => (
              <div key={row.label} className="rounded-2xl bg-cream-deep/60 px-4 py-3">
                <dt className="text-[11.5px] font-bold text-dim">{row.label}</dt>
                <dd className={cn('mt-0.5 truncate text-[13.5px] font-semibold', row.mono && 'font-mono text-[12px]')}>
                  {row.value}
                </dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="card p-6">
          <p className="panel-title mb-1">безопасность</p>
          <h2 className="text-xl">Смена пароля</h2>
          <p className="hint mt-1">После смены все активные сессии завершатся.</p>

          <form className="mt-5 space-y-4" onSubmit={changePassword} noValidate>
            <PasswordField
              label="Текущий пароль"
              autoComplete="current-password"
              value={oldPassword}
              error={errors.old_password}
              onChange={(event) => setOldPassword(event.target.value)}
            />
            <div className="grid gap-4 sm:grid-cols-2">
              <PasswordField
                label="Новый пароль"
                autoComplete="new-password"
                value={newPassword}
                error={errors.new_password}
                onChange={(event) => setNewPassword(event.target.value)}
              />
              <PasswordField
                label="Повтори новый"
                autoComplete="new-password"
                value={repeat}
                error={errors.repeat}
                onChange={(event) => setRepeat(event.target.value)}
              />
            </div>
            <Button type="submit" icon="lock" loading={busy}>
              Изменить пароль
            </Button>
          </form>
        </section>

        <section className="card border-coral/30 p-6">
          <p className="panel-title mb-2">сессия</p>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-[13.5px] text-sub">
              Выйдешь — refresh-токен отзовётся, локальная сессия очистится.
            </p>
            <Button
              variant="danger"
              icon="logout"
              onClick={async () => {
                await logout()
                push({ tone: 'sky', emoji: '👋', title: 'Ты вышел' })
                navigate('/login', { replace: true })
              }}
            >
              Выйти из аккаунта
            </Button>
          </div>
        </section>
      </div>
    </div>
  )
}
