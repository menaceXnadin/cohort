import React, { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { PasswordInput } from '@/components/ui/password-input';
import { Label } from '@/components/ui/label';
import Navbar from '@/components/Navbar';
import Footer from '@/components/Footer';
import { useAuth } from '@/contexts/useAuth';
import { PORTAL_HOME, portalRole } from '@/lib/portalRole';
import { CohortMark } from '@/components/brand/CohortMark';
import {
  ErrorCircle20Filled,
  Key20Regular,
} from '@fluentui/react-icons';

interface LoginFormData {
  email: string;
  password: string;
}

/** Each role's portal. The server decides the role; the sign-in form never asks for it. */
const homeForRole = (role: string | undefined): string => PORTAL_HOME[portalRole(role) ?? 'student'];

/** Fluent spinner (tiny) for in-button loading states. */
const ButtonSpinner = () => (
  <span
    className="h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent"
    aria-hidden
  />
);

const AUTH_BACKDROP: React.CSSProperties = {
  backgroundImage:
    'radial-gradient(55% 60% at 0% 0%, var(--brand-subtle) 0%, transparent 70%), radial-gradient(45% 55% at 100% 100%, var(--brand-subtle) 0%, transparent 70%)',
};

const labelClass = 'text-body-strong font-semibold text-text-primary';

const getErrorMessage = (err: unknown): string => {
  if (typeof err === 'string' && err) return err;
  if (typeof err === 'object' && err !== null) {
    const obj = err as Record<string, unknown>;
    if (typeof obj.message === 'string' && obj.message) return obj.message;
  }
  return 'Sign-in failed. Check your email and password and try again.';
};

const LoginPage = () => {
  const { register, handleSubmit, formState: { errors } } = useForm<LoginFormData>();
  const navigate = useNavigate();
  const location = useLocation();
  const { signIn } = useAuth();
  const [loginError, setLoginError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  /** Where ProtectedRoute sent the user from (e.g. a scanned check-in QR link with ?session&code),
   * if it belongs to this role's portal; otherwise the portal home. */
  const destinationFor = (home: string): string => {
    const from = (location.state as { from?: { pathname?: string; search?: string } } | null)?.from;
    const path = from?.pathname ?? '';
    const inPortal = path === home || path.startsWith(`${home}/`)
      || (home === '/student' && path.startsWith('/face-registration'));
    return inPortal ? `${path}${from?.search ?? ''}` : home;
  };

  const onSubmit = async (data: LoginFormData) => {
    setIsSubmitting(true);
    setLoginError(null);
    const { error, user: signedInUser } = await signIn(data.email, data.password);
    setIsSubmitting(false);

    if (error) {
      setLoginError(getErrorMessage(error));
      return;
    }
    navigate(destinationFor(homeForRole(signedInUser?.role)), { replace: true });
  };

  return (
    <div className="flex min-h-screen flex-col bg-surface-canvas text-text-primary">
      <Navbar />

      <main className="relative flex min-h-[calc(100vh-3.5rem)] flex-1 items-center justify-center overflow-hidden px-4 py-12">
        {/* Soft brand-tinted backdrop (pure CSS) */}
        <div className="pointer-events-none absolute inset-0" style={AUTH_BACKDROP} aria-hidden />

        <div className="relative w-full max-w-[440px] space-y-3">
          <div className="w-full rounded-lg bg-surface-default p-8 shadow-xl sm:p-11">
            {/* Brand */}
            <div className="flex items-center gap-2">
              <CohortMark className="h-6 w-6" />
              <span className="text-subheading text-text-primary">Cohort</span>
            </div>

            <h1 className="mt-6 text-page-title text-text-primary">Sign in</h1>
            <p className="mt-1 text-body text-text-secondary">
              Students, teachers and staff all sign in here. You'll go straight to your own portal.
            </p>

            {loginError && (
              <div
                role="alert"
                className="mt-5 flex items-start gap-2 rounded-md border border-status-error-border bg-status-error-subtle px-3 py-2 text-body text-text-primary"
              >
                <ErrorCircle20Filled className="mt-px shrink-0 text-status-error" aria-hidden />
                <span>{loginError}</span>
              </div>
            )}

            <form onSubmit={handleSubmit(onSubmit)} className="mt-6 space-y-4" noValidate>
              <div className="space-y-1.5">
                <Label htmlFor="email" className={labelClass}>
                  Email
                </Label>
                <Input
                  id="email"
                  type="email"
                  autoComplete="username"
                  placeholder="name@institution.edu"
                  autoFocus
                  aria-invalid={!!errors.email}
                  aria-describedby={errors.email ? 'email-error' : undefined}
                  {...register('email', {
                    required: 'Email is required',
                    pattern: {
                      value: /^[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}$/i,
                      message: 'Invalid email address',
                    },
                  })}
                />
                {errors.email && (
                  <p id="email-error" className="text-caption text-status-error">{errors.email.message}</p>
                )}
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="password" className={labelClass}>
                  Password
                </Label>
                <PasswordInput
                  id="password"
                  autoComplete="current-password"
                  placeholder="Enter password"
                  aria-invalid={!!errors.password}
                  aria-describedby={errors.password ? 'password-error' : undefined}
                  {...register('password', { required: 'Password is required' })}
                />
                {errors.password && (
                  <p id="password-error" className="text-caption text-status-error">{errors.password.message}</p>
                )}
              </div>

              <div>
                <Link
                  to="/forgot-password"
                  className="text-body text-brand-foreground hover:text-brand-foreground-hover hover:underline"
                >
                  Forgot password?
                </Link>
              </div>

              <div className="flex justify-end pt-2">
                <Button type="submit" disabled={isSubmitting} className="min-w-[120px] font-semibold">
                  {isSubmitting ? (
                    <>
                      <ButtonSpinner />
                      Signing in...
                    </>
                  ) : (
                    'Sign in'
                  )}
                </Button>
              </div>
            </form>
          </div>

          {/* Secondary "sign-in options" style card */}
          <div className="flex w-full items-center gap-3 rounded-lg bg-surface-default px-8 py-3 shadow sm:px-11">
            <Key20Regular className="shrink-0 text-text-secondary" aria-hidden />
            <p className="text-body text-text-secondary">
              Need access? Contact the department system administrator. New here?{' '}
              <Link to="/apply" className="text-brand-foreground hover:text-brand-foreground-hover hover:underline">Apply to study</Link>.
            </p>
          </div>
        </div>
      </main>

      <Footer />
    </div>
  );
};

export default LoginPage;
