import { AlertTriangle, CheckCircle2, Circle, Clock, FileText, PauseCircle, XCircle } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';

import { toneColors, type Tone } from '@/theme/tokens';

import { Badge } from './ui';

const STATUS_TONE: Record<string, Tone> = {
  intake: 'neutral',
  eligibility: 'neutral',
  ineligible: 'danger',
  documents: 'neutral',
  readback: 'primary',
  on_hold_review: 'warning',
  draft_saving: 'info',
  draft_saved: 'info',
  draft: 'info',
  submitted: 'primary',
  under_review: 'primary',
  query_raised: 'warning',
  approved: 'success',
  completed: 'success',
  rejected: 'danger',
  failed: 'danger',
};

export const KNOWN_STATUSES = Object.keys(STATUS_TONE);

export function statusTone(status: string): Tone {
  return STATUS_TONE[status] ?? 'neutral';
}

function StatusIcon({ tone, status }: { tone: Tone; status: string }) {
  const color = toneColors[tone].fg;
  const p = { color, size: 16, accessibilityElementsHidden: true } as const;
  if (tone === 'success') return <CheckCircle2 {...p} />;
  if (tone === 'danger') return <XCircle {...p} />;
  if (status === 'on_hold_review') return <PauseCircle {...p} />;
  if (tone === 'warning') return <AlertTriangle {...p} />;
  if (tone === 'info') return <FileText {...p} />;
  if (tone === 'primary') return <Clock {...p} />;
  return <Circle {...p} />;
}

/** Status is text first; colour and icon only reinforce it. */
export function StatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  const tone = statusTone(status);
  const label = t(`status.${status}`, { defaultValue: status.replace(/_/g, ' ') });
  return <Badge label={label} tone={tone} icon={<StatusIcon tone={tone} status={status} />} />;
}
