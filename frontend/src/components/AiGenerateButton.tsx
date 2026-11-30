import {useState} from 'react';
import {grantAiConsent, hasAiConsent} from '../utils/aiConsent.ts';
import './AiGenerateButton.css';

interface AiGenerateButtonProps {
  analysisId: string;
  provider?: string | null;
  description?: string;
  onConfirm: () => void;
}

const DEFAULT_DESCRIPTION =
  'This sends file source and static-analysis metadata to your configured provider.';

/**
 * Centered AI "Generate overview" button with an inline first-time consent
 * confirmation before data is sent to the configured AI provider.
 */
export function AiGenerateButton({
  analysisId,
  provider,
  description = DEFAULT_DESCRIPTION,
  onConfirm,
}: AiGenerateButtonProps) {
  const [confirming, setConfirming] = useState(false);
  const [dontAskAgain, setDontAskAgain] = useState(false);

  const handleGenerateClick = () => {
    if (hasAiConsent(analysisId)) {
      onConfirm();
      return;
    }
    setConfirming(true);
  };

  const handleConfirm = () => {
    grantAiConsent(analysisId, dontAskAgain);
    setConfirming(false);
    onConfirm();
  };

  if (confirming) {
    const providerName = provider && provider.trim() ? provider : 'OpenAI';
    return (
      <div
        className="ai-consent"
        role="region"
        aria-label={`Confirm sending code to ${providerName}`}
      >
        <p className="ai-consent__title">Send code to {providerName}?</p>
        <p className="ai-consent__body">{description}</p>
        <label className="ai-consent__checkbox">
          <input
            type="checkbox"
            checked={dontAskAgain}
            onChange={event => setDontAskAgain(event.target.checked)}
          />
          <span>Don&apos;t ask again</span>
        </label>
        <div className="ai-consent__actions">
          <button
            type="button"
            className="button button--quiet"
            onClick={() => setConfirming(false)}
          >
            Cancel
          </button>
          <button
            type="button"
            className="ai-generate__button ai-generate__button--compact"
            onClick={handleConfirm}
          >
            Send &amp; Generate
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="ai-generate">
      <button
        type="button"
        className="ai-generate__button"
        onClick={handleGenerateClick}
      >
        <svg
          className="ai-generate__icon"
          viewBox="0 0 20 20"
          fill="currentColor"
          aria-hidden="true"
        >
          <path d="M9.5 1.75a.6.6 0 0 1 1.12 0l1.42 3.83a4 4 0 0 0 2.38 2.38l3.83 1.42a.6.6 0 0 1 0 1.12l-3.83 1.42a4 4 0 0 0-2.38 2.38l-1.42 3.83a.6.6 0 0 1-1.12 0l-1.42-3.83a4 4 0 0 0-2.38-2.38L1.87 10.5a.6.6 0 0 1 0-1.12L5.7 7.96a4 4 0 0 0 2.38-2.38L9.5 1.75Z" />
          <path d="M15.8 2.1a.35.35 0 0 1 .65 0l.42 1.15a1.2 1.2 0 0 0 .72.72l1.15.42a.35.35 0 0 1 0 .65l-1.15.42a1.2 1.2 0 0 0-.72.72l-.42 1.15a.35.35 0 0 1-.65 0l-.42-1.15a1.2 1.2 0 0 0-.72-.72l-1.15-.42a.35.35 0 0 1 0-.65l1.15-.42a1.2 1.2 0 0 0 .72-.72l.42-1.15Z" />
        </svg>
        <span>Generate overview</span>
      </button>
    </div>
  );
}
