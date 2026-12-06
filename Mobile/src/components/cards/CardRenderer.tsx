import type { ChatCard } from '@/lib/api/types';

import { ApprovalCard } from './ApprovalCard';
import { DocumentsNeededCard } from './DocumentsNeededCard';
import { DraftSavedCard } from './DraftSavedCard';
import { EligibilityCard } from './EligibilityCard';
import { HoldCard } from './HoldCard';
import { InfoCard } from './InfoCard';
import { LinkPortalCard } from './LinkPortalCard';

/** Renders one assistant card by type. Unknown types render nothing (forward compatible). */
export function CardRenderer({ card, caseId }: { card: ChatCard; caseId?: string | null }) {
  switch (card.type) {
    case 'eligibility':
      return <EligibilityCard data={card.data} />;
    case 'documents_needed':
      return <DocumentsNeededCard data={card.data} caseId={caseId} />;
    case 'approval':
      return <ApprovalCard data={card.data} />;
    case 'draft_saved':
      return <DraftSavedCard data={card.data} />;
    case 'hold':
      return <HoldCard data={card.data} />;
    case 'link_portal':
      return <LinkPortalCard />;
    case 'info':
      return <InfoCard data={card.data} />;
    default:
      return null;
  }
}
