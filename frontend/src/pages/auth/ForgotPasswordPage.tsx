import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError, api } from '@/api'
import { useToast } from '@/state/toast'
import { Logo } from '@/components/layout/Background'
import { Button } from '@/components/ui/Button'
import { TextField } from '@/components/ui/Field'

export function ForgotPasswordPage() {
  const navigate = useNavigate()
  const { push } = useToast()
  const [email, setEmail] = useState('')
  const [fieldError, setFieldError] = useState<string | undefined>(undefined)
  const [serverError, setServerError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setFieldError(undefined)
    setServerError(null)

    if (!email.trim()) {
      setFieldError('Введи почту')
      return
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setFieldError('Похоже, это не почта')
      return
    }

    setBusy(true)
    try {
      await api.requestPasswordReset(email.trim())
      push({
        tone: 'mint',
        title: 'Код отправлен',
        text: 'Проверь почту. Код действует ограниченное время.',
      })
      navigate(`/reset-password?email=${encodeURIComponent(email.trim())}`)
    } catch (caught) {
      setServerError(
        caught instanceof ApiError ? caught.message : 'Не удалось связаться с сервером',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto flex min-h-dvh max-w-[420px] items-center px-5 py-10">
      <section className="card w-full p-6 sm:p-8">
        <div className="mb-6 flex items-center gap-3">
          <Logo size={42} />
          <div>
            <p className="font-display text-base font-extrabold">PythoNyashka</p>
            <p className="font-mono text-[11px] text-dim">няшка по стеку</p>
          </div>
        </div>

        <p className="panel-title mb-1">восстановление</p>
        <h2 className="text-2xl">Сброс пароля</h2>
        <p className="hint mt-1">Введи почту — пришлём код, чтобы вернуть доступ к аккаунту.</p>

        <form className="mt-6 space-y-4" onSubmit={submit} noValidate>
          <TextField
            label="Почта"
            type="email"
            autoComplete="email"
            placeholder="you@nyashka.dev"
            value={email}
            error={fieldError}
            onChange={(event) => setEmail(event.target.value)}
          />

          {serverError && (
            <p className="error-text rounded-2xl border border-coral/40 bg-coral-soft px-4 py-3">
              {serverError}
            </p>
          )}

          <Button type="submit" size="lg" className="w-full" loading={busy} iconRight="arrow-right">
            Получить код
          </Button>
        </form>

        <p className="mt-6 text-center text-[13.5px] text-sub">
          Вспомнил пароль?{' '}
          <Link to="/login" className="link">
            Войти
          </Link>
        </p>
      </section>
    </div>
  )
}