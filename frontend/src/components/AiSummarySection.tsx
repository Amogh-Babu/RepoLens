import {useEffect, useState} from 'react';
import {loadAiStatus} from '../api/aiStatus.ts';
import {useApiClient} from '../api/apiClientContext.ts';
import {describeError} from '../api/describeError.ts';
import {ApiError} from '../api/errors.ts';
import type {FileSummary} from '../api/types.ts';
import {AiGenerateButton} from './AiGenerateButton.tsx';
import {AiSummaryDetails} from './AiSummaryDetails.tsx';
import {ErrorBanner} from './ErrorBanner.tsx';

interface AiSummarySectionProps {
  analysisId: string;
  path: string;
  onSelectFile?: (path: string) => void;
}

type State =
  | {kind: 'checking'}
  | {kind: 'disabled'}
  | {kind: 'idle'; provider: string | null}
  | {kind: 'generating'; provider: string | null; previous: FileSummary | null}
  | {kind: 'ready'; provider: string | null; data: FileSummary}
  | {
      kind: 'failed';
      provider: string | null;
      error: ApiError;
      previous: FileSummary | null;
    };

function toApiError(error: unknown): ApiError {
  return error instanceof ApiError
    ? error
    : new ApiError('UNKNOWN', 'The AI overview could not be loaded.');
}

/** Cache-read and explicit-generation controller for the existing overview UI. */
export function AiSummarySection({
  analysisId,
  path,
  onSelectFile,
}: AiSummarySectionProps) {
  const api = useApiClient();
  const key = `${analysisId}\n${path}`;
  const [entry, setEntry] = useState<{key: string; state: State}>({
    key,
    state: {kind: 'checking'},
  });
  const state: State = entry.key === key ? entry.state : {kind: 'checking'};

  useEffect(() => {
    const controller = new AbortController();
    const settle = (next: State) => {
      if (!controller.signal.aborted) setEntry({key, state: next});
    };
    void (async () => {
      try {
        const status = await loadAiStatus(api);
        if (!status.enabled) {
          settle({kind: 'disabled'});
          return;
        }
        const data = await api.getFileSummary(analysisId, path, {
          signal: controller.signal,
        });
        settle(
          data.status === 'completed'
            ? {kind: 'ready', provider: status.provider, data}
            : {kind: 'idle', provider: status.provider},
        );
      } catch (error: unknown) {
        const apiError = toApiError(error);
        if (apiError.code === 'ABORTED') return;
        settle(
          apiError.code === 'AI_DISABLED'
            ? {kind: 'disabled'}
            : {kind: 'failed', provider: null, error: apiError, previous: null},
        );
      }
    })();
    return () => controller.abort();
  }, [api, analysisId, path, key]);

  const generate = (regenerate: boolean) => {
    const provider = 'provider' in state ? state.provider : null;
    const previous =
      state.kind === 'ready'
        ? state.data
        : state.kind === 'failed'
          ? state.previous
          : null;
    setEntry({key, state: {kind: 'generating', provider, previous}});
    api
      .generateFileSummary(analysisId, path, {regenerate})
      .then(data => {
        setEntry(current =>
          current.key === key
            ? {key, state: {kind: 'ready', provider, data}}
            : current,
        );
      })
      .catch((error: unknown) => {
        const apiError = toApiError(error);
        setEntry(current =>
          current.key === key
            ? {
                key,
                state:
                  apiError.code === 'AI_DISABLED'
                    ? {kind: 'disabled'}
                    : {kind: 'failed', provider, error: apiError, previous},
              }
            : current,
        );
      });
  };

  if (state.kind === 'checking' || state.kind === 'disabled') return null;
  const data =
    state.kind === 'ready'
      ? state.data
      : 'previous' in state
        ? state.previous
        : null;

  return (
    <>
      {state.kind === 'idle' && (
        <AiGenerateButton
          key={key}
          analysisId={analysisId}
          provider={state.provider}
          onConfirm={() => generate(false)}
        />
      )}
      {state.kind === 'generating' && data === null && (
        <div
          className="ai-skeleton"
          role="status"
          aria-label="Generating AI overview…"
        >
          <span className="ai-skeleton-line ai-skeleton-line--wide" />
          <span className="ai-skeleton-line ai-skeleton-line--full" />
          <span className="ai-skeleton-line ai-skeleton-line--mid" />
        </div>
      )}
      {state.kind === 'failed' && (
        <ErrorBanner
          error={describeError(state.error)}
          onRetry={() => generate(data !== null)}
        />
      )}
      {data?.summary !== null && data?.summary !== undefined && (
        <AiSummaryDetails
          summary={data.summary}
          metadata={data.metadata}
          provider={'provider' in state ? state.provider : null}
          onSelectFile={onSelectFile}
          onRegenerate={() => generate(true)}
          regenerating={state.kind === 'generating'}
        />
      )}
    </>
  );
}
