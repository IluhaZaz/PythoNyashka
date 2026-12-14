import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ApiError, api } from '@/api'
import { useToast } from '@/state/toast'
import { Logo } from '@/components/layout/Background'
import { Button } from '@/components/ui/Button'
import { PasswordField, TextField } from '@/components/ui/Field'

export function ResetPasswordPage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const email = params.get('email') ?? ''
  const { push } = useToast()
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setError(null)

    if (!email.trim()) {
      setError('Не хватает почты. Вернись на шаг назад.')
      return
    }
    if (!/^\d{6}$/.test(code.trim())) {
      setError('Код — это 6 цифр из письма')
      return
    }
    if (password.length < 8) {
      setError('Пароль должен быть не короче 8 символов')
      return
    }
    if (password !== repeat) {
      setError('Пароли не совпадают')
      return
    }

    setBusy(true)
    try {
      await api.confirmPasswordReset(email.trim(), code.trim(), password)
      push({
        tone: 'mint',
        title: 'Пароль обновлён',
        text: 'Теперь можно войти с новым паролем.',
      })
      navigate('/login', { replace: true })
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Не удалось связаться с сервером')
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
        <h2 className="text-2xl">Новый пароль</h2>
        <p className="hint mt-1">
          Код ушёл на {email.trim() || 'твою почту'}. Введи его и задай новый пароль.
        </p>

        <form className="mt-6 space-y-4" onSubmit={submit} noValidate>
          <TextField
            label="Код из письма"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            placeholder="123456"
            value={code}
            onChange={(event) => setCode(event.target.value)}
          />
          <PasswordField
            label="Новый пароль"
            autoComplete="new-password"
            placeholder="Минимум 8 символов"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <PasswordField
            label="Повтори пароль"
            autoComplete="new-password"
            value={repeat}
            onChange={(event) => setRepeat(event.target.value)}
          />

          {error && (
            <p className="error-text rounded-2xl border border-coral/40 bg-coral-soft px-4 py-3">
              {error}
            </p>
          )}

          <Button type="submit" size="lg" className="w-full" loading={busy} iconRight="check">
            Сохранить пароль
          </Button>
        </form>

        <p className="mt-6 text-center text-[13.5px] text-sub">
          Код не пришёл?{' '}
          <Link to="/forgot-password" className="link">
            Отправить снова
          </Link>
        </p>
      </section>
    </div>
  )
}