import { QRCodeSVG } from 'qrcode.react'
import { type FormEvent, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'

import { canAccessRoute, getDefaultRouteForRole, useAuth } from '../context/authState'

interface LocationState {
  from?: {
    pathname?: string
  }
}

function resolvePostLoginPath(roleKey: string, state: unknown): string {
  const fromPath = (state as LocationState | null)?.from?.pathname
  if (
    typeof fromPath === 'string' &&
    fromPath.startsWith('/') &&
    !fromPath.startsWith('//') &&
    fromPath !== '/login' &&
    fromPath !== '/' &&
    canAccessRoute(roleKey, fromPath)
  ) {
    return fromPath
  }
  return getDefaultRouteForRole(roleKey)
}

export default function LoginPage() {
  const { user, isLoading, mfaChallenge, login, verifyTotp, cancelMfa } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()

  const [identifier, setIdentifier] = useState('')
  const [password, setPassword] = useState('')
  const [totpCode, setTotpCode] = useState('')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [copiedSecret, setCopiedSecret] = useState(false)

  if (!isLoading && user && !mfaChallenge) {
    return <Navigate to={resolvePostLoginPath(user.role_key, location.state)} replace />
  }

  const handleLoginSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setErrorMessage(null)
    setCopiedSecret(false)

    const trimmedIdentifier = identifier.trim()
    if (!trimmedIdentifier || !password) {
      setErrorMessage('Enter both your email or username and password.')
      return
    }

    setIsSubmitting(true)
    try {
      const result = await login(trimmedIdentifier, password)
      if (result.status === 'authenticated') {
        navigate(resolvePostLoginPath(result.user.role_key, location.state), { replace: true })
      } else {
        setTotpCode('')
      }
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Unable to sign in.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleTotpSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setErrorMessage(null)

    const normalizedCode = totpCode.trim()
    if (!/^[0-9]{6}$/.test(normalizedCode)) {
      setErrorMessage('Enter the 6-digit code from your authenticator app.')
      return
    }

    setIsSubmitting(true)
    try {
      const result = await verifyTotp(normalizedCode)
      navigate(resolvePostLoginPath(result.user.role_key, location.state), { replace: true })
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Invalid authenticator code.')
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleCopySecret = async () => {
    const secret = mfaChallenge?.setupData?.secret
    if (!secret) {
      return
    }
    try {
      await navigator.clipboard.writeText(secret)
      setCopiedSecret(true)
    } catch {
      setCopiedSecret(false)
    }
  }

  const handleCancelMfa = () => {
    setErrorMessage(null)
    setTotpCode('')
    setPassword('')
    setCopiedSecret(false)
    cancelMfa()
  }

  if (mfaChallenge) {
    const isSetup = !mfaChallenge.totpEnrolled
    return (
      <section className="panel auth-card" aria-labelledby="mfa-heading">
        <h2 id="mfa-heading">
          {isSetup ? 'Set up two-factor authentication' : 'Two-factor verification'}
        </h2>
        <p className="muted">
          {isSetup
            ? 'Scan the QR code with Google Authenticator, Microsoft Authenticator, or Authy (or enter the setup key manually below), then enter the 6-digit code.'
            : 'Enter the 6-digit verification code from your authenticator app to finish signing in.'}
        </p>

        {errorMessage && (
          <div className="alert-error" role="alert">
            {errorMessage}
          </div>
        )}

        {isSetup && mfaChallenge.setupData && (
          <div className="totp-setup-panel">
            <div className="totp-qr-wrapper">
              <QRCodeSVG
                value={mfaChallenge.setupData.provisioning_uri}
                size={192}
                level="M"
                marginSize={2}
                role="img"
                aria-label="Authenticator app QR code"
              />
            </div>
            <div>
              <span className="field-hint">Manual setup secret</span>
              <code className="totp-secret-box">{mfaChallenge.setupData.secret}</code>
              <button
                type="button"
                className="btn-secondary"
                onClick={handleCopySecret}
              >
                {copiedSecret ? 'Secret copied' : 'Copy secret'}
              </button>
            </div>
            <div>
              <span className="field-hint">Provisioning URI</span>
              <code className="totp-secret-box">{mfaChallenge.setupData.provisioning_uri}</code>
            </div>
          </div>
        )}

        <form className="form-stack" onSubmit={handleTotpSubmit} noValidate>
          <div className="form-field">
            <label htmlFor="totp-code">6-digit authenticator code</label>
            <input
              id="totp-code"
              name="code"
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              pattern="[0-9]{6}"
              className="text-input"
              value={totpCode}
              onChange={(event) => setTotpCode(event.target.value.replace(/[^0-9]/g, '').slice(0, 6))}
              disabled={isSubmitting}
              required
            />
          </div>

          <div className="form-actions">
            <button type="submit" className="btn-primary" disabled={isSubmitting}>
              {isSubmitting ? 'Verifying…' : 'Verify code'}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={handleCancelMfa}
              disabled={isSubmitting}
            >
              Back to sign in
            </button>
          </div>
        </form>
      </section>
    )
  }

  return (
    <section className="panel auth-card" aria-labelledby="login-heading">
      <h2 id="login-heading">Sign in to AfyaCity AI</h2>
      <p className="muted">
        Use your assigned username or email address and password to access your facility workspace.
      </p>

      {errorMessage && (
        <div className="alert-error" role="alert">
          {errorMessage}
        </div>
      )}

      <form className="form-stack" onSubmit={handleLoginSubmit} noValidate>
        <div className="form-field">
          <label htmlFor="login-identifier">Email or username</label>
          <input
            id="login-identifier"
            name="identifier"
            type="text"
            autoComplete="username"
            className="text-input"
            value={identifier}
            onChange={(event) => setIdentifier(event.target.value)}
            disabled={isSubmitting}
            required
          />
        </div>

        <div className="form-field">
          <label htmlFor="login-password">Password</label>
          <input
            id="login-password"
            name="password"
            type="password"
            autoComplete="current-password"
            className="text-input"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            disabled={isSubmitting}
            required
          />
        </div>

        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
    </section>
  )
}
