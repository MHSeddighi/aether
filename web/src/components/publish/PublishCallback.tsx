/**
 * The route Zarinpal sends the user back to after checkout.
 *
 * The gateway appends `?payment_id=<id>` (we put it in the callback URL) plus `?Status=OK`.
 * Landing here immediately verifies: a settled answer marks the bot publishable in place, then the
 * user continues to the studio's delivery tab where publish starts the production build. Storage
 * guards against a tab-shadowed double verify — a repeat visit is a no-op server side anyway.
 */
import { useEffect, useState } from 'react';
import { useNavigate } from '@tanstack/react-router';
import { paymentsApi, ApiError } from '../../lib/api';
import { queryKeys, queryClient } from '../../lib/queries';
import { useWorkspace } from '../../context/WorkspaceContext';
import { TechLoadingAnimation } from '../ui/TechLoadingAnimation';

export const PublishCallbackPage: React.FC<{ paymentId?: string; autoBotId?: boolean }> = ({ paymentId }) => {
  const search = { payment_id: paymentId as string | undefined };
  const { t } = useWorkspace();
  const navigate = useNavigate();
  const [state, setState] = useState<'verifying' | 'paid' | 'failed' | 'payment'>('verifying');
  const [message, setMessage] = useState('');

  useEffect(() => {
    if (!search.payment_id) {
      setState('payment');
      setMessage(t.publishCallbackMissing);
      return;
    }
    void (async () => {
      try {
        const settled = await paymentsApi.verify(String(search.payment_id));
        if (settled.status === 'paid') {
          // Refetch so the phase badge in the studio reflects the settlement right away.
          void queryClient.invalidateQueries({ queryKey: queryKeys.bots });
          setState('paid');
          setTimeout(
            () => void navigate({ to: `/bots/$botId/studio`, params: { botId: settled.botId } }),
            1_200
          );
        } else {
          setState('failed');
          setMessage(settled.failure?.message ?? t.publishCallbackFailed);
        }
      } catch (error) {
        setState('failed');
        setMessage(
          error instanceof ApiError ? error.message : error instanceof Error ? error.message : String(error)
        );
      }
    })();
  }, [search.payment_id, t.publishCallbackMissing, t.publishCallbackFailed, navigate]);

  return (
    <div className="h-screen w-screen flex flex-col items-center justify-center gap-4 bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)]">
      {state === 'verifying' && (
        <>
          <TechLoadingAnimation variant="circular" size="lg" />
          <p className="text-sm">{t.publishCallbackVerifying}</p>
        </>
      )}
      {state === 'paid' && (
        <>
          <p className="text-sm font-semibold text-[var(--md-sys-color-primary)]">
            {t.publishCallbackPaid}
          </p>
          <p className="text-xs text-[var(--md-sys-color-on-surface-variant)]">
            {t.publishCallbackRedirecting}
          </p>
        </>
      )}
      {(state === 'failed' || state === 'payment') && (
        <>
          <p className="text-sm font-semibold text-[var(--md-sys-color-error)]">
            {t.publishCallbackFailed}
          </p>
          <p className="text-xs text-[var(--md-sys-color-on-surface-variant)] max-w-sm text-center leading-relaxed">
            {message}
          </p>
          <button
            type="button"
            onClick={() => void navigate({ to: '/bots' })}
            className="h-9 px-4 rounded-lg bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] text-xs font-semibold hover:opacity-90 transition-opacity"
          >
            {t.backToBots}
          </button>
        </>
      )}
    </div>
  );
};

