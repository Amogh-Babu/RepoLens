import {useEffect, useState} from 'react';
import {loadAiStatus} from '../api/aiStatus.ts';
import {useApiClient} from '../api/apiClientContext.ts';
import {describeError} from '../api/describeError.ts';
import {ApiError} from '../api/errors.ts';
import type {
  SearchIntent,
  SearchOverviewResponse,
  SearchOverviewStep,
} from '../api/types.ts';
import {AiGenerateButton} from './AiGenerateButton.tsx';
import {AiSummaryContent} from './AiSummaryContent.tsx';
import {ErrorBanner} from './ErrorBanner.tsx';
import './SearchAiOverview.css';

interface SearchAiOverviewProps {
  analysisId: string;
  /** Query whose reading list is shown. */
  query: string;
  intent?: SearchIntent | null;
  onSelectFile: (path: string) => void;
}

type State =
  | {kind: 'checking'}
  | {kind: 'disabled'}
  | {kind: 'idle'; provider: string | null}
  | {
      kind: 'generating';
      provider: string | null;
      previous: SearchOverviewResponse | null;
    }
  | {kind: 'ready'; provider: string | null; data: SearchOverviewResponse}
  | {
      kind: 'failed';
      provider: string | null;
      error: ApiError;
      previous: SearchOverviewResponse | null;
    };

function toApiError(error: unknown): ApiError {
  return error instanceof ApiError
    ? error
    : new ApiError('UNKNOWN', 'The AI overview could not be loaded.');
}

/**
 * AI overview above the reading list: where to start and what to read next.
 * Reads the cache automatically; only a click asks the model.
 */
export function SearchAiOverview({
  analysisId,
  query,
  intent = null,
  onSelectFile,
}: SearchAiOverviewProps) {
  const api = useApiClient();
  const key = `${analysisId}\n${query}\n${intent ?? ''}`;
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
        const data = await api.getSearchOverview(
          analysisId,
          {q: query, intent},
          {signal: controller.signal},
        );
        settle(
          data.status === 'notGenerated'
            ? {kind: 'idle', provider: status.provider}
            : {kind: 'ready', provider: status.provider, data},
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
  }, [api, analysisId, query, intent, key]);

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
      .generateSearchOverview(analysisId, {q: query, intent}, {regenerate})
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
  const overview = data?.overview ?? null;

  return (
    <section className="search-ai" aria-label="AI search overview">
      <div className="search-ai__header">
        <span className="search-ai__badge">AI overview</span>
        {overview !== null && state.kind !== 'generating' && (
          <button
            type="button"
            className="ai-regenerate-icon"
            title="Regenerate"
            aria-label="Regenerate"
            onClick={() => generate(true)}
          >
            <svg viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path
                d="M13.5 8a5.5 5.5 0 1 1-1.35-3.6M13.5 2.5v2.75h-2.75"
                stroke="currentColor"
                strokeWidth="1.7"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
        )}
      </div>
      {state.kind === 'idle' && (
        <AiGenerateButton
          key={key}
          analysisId={analysisId}
          provider={state.provider}
          description="This sends matching file names, symbols, and cached summaries to your configured provider."
          onConfirm={() => generate(false)}
        />
      )}
      {state.kind === 'generating' && overview === null && (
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
          onRetry={() => generate(overview !== null)}
        />
      )}
      {data?.status === 'noResults' && (
        <p className="search-ai__muted">
          No files match this search, so there is nothing to summarize.
        </p>
      )}
      {overview !== null && (
        <>
          <div className="search-ai__summary">
            <AiSummaryContent text={overview.summary} />
          </div>
          <div className="search-ai__step">
            <p className="search-ai__label">Start here</p>
            <StepButton step={overview.startHere} onSelect={onSelectFile} />
          </div>
          {overview.readNext.length > 0 && (
            <div className="search-ai__step">
              <p className="search-ai__label">Then read</p>
              <ol className="search-ai__list">
                {overview.readNext.map(step => (
                  <li key={step.path}>
                    <StepButton step={step} onSelect={onSelectFile} />
                  </li>
                ))}
              </ol>
            </div>
          )}
          {overview.uncertainties.length > 0 && (
            <div className="search-ai__step">
              <p className="search-ai__label">Not sure about</p>
              <ul className="search-ai__uncertainties">
                {overview.uncertainties.map((item, index) => (
                  <li key={index}>
                    <AiSummaryContent text={item} />
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="search-ai__disclaimer">
            AI-generated — check the files.
          </p>
          {state.kind === 'generating' && (
            <p className="search-ai__muted" role="status">
              Regenerating…
            </p>
          )}
        </>
      )}
    </section>
  );
}

function StepButton({
  step,
  onSelect,
}: {
  step: SearchOverviewStep;
  onSelect: (path: string) => void;
}) {
  return (
    <div className="search-ai__file">
      <button
        type="button"
        className="search-ai__path"
        onClick={() => onSelect(step.path)}
      >
        <code>{step.path}</code>
      </button>
      <div className="search-ai__reason">
        <AiSummaryContent text={step.reason} />
      </div>
    </div>
  );
}
