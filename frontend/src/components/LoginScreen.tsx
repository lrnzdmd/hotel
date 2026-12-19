import { Building2, LockKeyhole, ShieldCheck } from "lucide-react";
import { type FormEvent, useState } from "react";

import { LanguageSelect } from "@/components/LanguageSelect";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n";
import { ApiError, type AuthMeResponse, login } from "@/lib/api/client";

interface LoginScreenProps {
  onSuccess: (auth: AuthMeResponse) => void;
}

export function LoginScreen({ onSuccess }: LoginScreenProps) {
  const { m } = useI18n();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setIsSubmitting(true);

    try {
      const auth = await login({ email: email.trim(), password });
      onSuccess(auth);
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 429) {
          setErrorMessage(m.login.tooManyAttempts);
        } else if (error.status === 401) {
          setErrorMessage(m.login.wrongCredentials);
        } else {
          setErrorMessage(m.login.unavailable);
        }
      } else {
        setErrorMessage(m.login.offline);
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6 py-12">
      <div className="mb-4 flex justify-end">
        <LanguageSelect tone="light" />
      </div>
      <div className="rounded-2xl border border-stone-200 bg-white p-8 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-stone-900 text-stone-50">
            <Building2 className="h-6 w-6" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-stone-900">Hotel Copilot</h1>
            <p className="text-sm text-stone-600">{m.login.subtitle}</p>
          </div>
        </div>

        <form className="mt-8 space-y-5" onSubmit={(e) => void handleSubmit(e)}>
          <div>
            <label htmlFor="login-email" className="block text-sm font-medium text-stone-800">
              {m.login.email}
            </label>
            <input
              id="login-email"
              name="email"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder={m.login.emailPlaceholder}
              className="mt-1.5 block w-full rounded-lg border border-stone-300 bg-white px-3.5 py-2.5 text-base text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/15"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block text-sm font-medium text-stone-800">
              {m.login.password}
            </label>
            <input
              id="login-password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={m.login.passwordPlaceholder}
              className="mt-1.5 block w-full rounded-lg border border-stone-300 bg-white px-3.5 py-2.5 text-base text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/15"
            />
          </div>

          {errorMessage && (
            <div
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800"
            >
              {errorMessage}
            </div>
          )}

          <Button type="submit" size="lg" className="w-full" disabled={isSubmitting}>
            <LockKeyhole className="h-4 w-4" aria-hidden="true" />
            {isSubmitting ? m.login.submitting : m.login.submit}
          </Button>
        </form>

        <div className="mt-6 flex items-center gap-2 rounded-lg bg-stone-50 px-3 py-2 text-xs text-stone-600">
          <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
          <span>{m.login.localOnly}</span>
        </div>
      </div>
    </main>
  );
}
