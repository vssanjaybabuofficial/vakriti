import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react-native';
import type { ReactNode } from 'react';

import { CardRenderer } from '@/components/cards/CardRenderer';
import { StatusBadge } from '@/components/StatusBadge';
import type { ChatCard } from '@/lib/api/types';
import i18n from '@/lib/i18n';

/** Worst-case fixtures (break-ui): kept as a regression test for odd but realistic backend data. */
const qc = new QueryClient({ defaultOptions: { queries: { enabled: false } } });
const wrap = (ui: ReactNode) => render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);

afterAll(async () => {
  qc.clear();
  await i18n.changeLanguage('en');
});

describe('worst-case data', () => {
  it('eligibility card tolerates empty lists and rules without ids', async () => {
    const card = {
      type: 'eligibility',
      data: { scheme: 'UNKNOWN_SCHEME_CODE_FROM_FUTURE', outcome: 'needs_info', cited_rules: [{ id: '' }], failed_rules: [], missing_documents: [] },
    } as unknown as ChatCard;
    await wrap(<CardRenderer card={card} />);
    expect(screen.getByText('No rule details were shared.')).toBeTruthy();
    expect(screen.getByText(/UNKNOWN_SCHEME_CODE_FROM_FUTURE/)).toBeTruthy();
  });

  it('approval card renders long unbroken values and missing lists', async () => {
    const card = {
      type: 'approval',
      data: {
        proposal_id: 'P',
        scheme: 'DIC',
        fields: [
          { key: 'address', label: 'Address', value: 'No.12/4B, Thiruvalluvar Salai, Near Old Bus Stand, Ward 23, North District, Demo State 600001' },
          { key: 'applicant_name', label: 'Applicant Name', value: 'அருள்மொழிவர்மன் சுந்தரமூர்த்தி இராஜேந்திரசோழன்' },
          { key: 'community', label: 'Community', value: '' },
        ],
      },
    } as unknown as ChatCard;
    await wrap(<CardRenderer card={card} />);
    expect(screen.getByText('அருள்மொழிவர்மன் சுந்தரமூர்த்தி இராஜேந்திரசோழன்')).toBeTruthy();
    expect(screen.getByText('—')).toBeTruthy();
    expect(screen.queryByText('Left for you to do')).toBeNull();
  });

  it('status badge falls back to readable text for unknown statuses, in Tamil too', async () => {
    await i18n.changeLanguage('ta');
    await wrap(<StatusBadge status="on_hold_review" />);
    expect(screen.getByText('கைமுறை சரிபார்ப்பு தேவை')).toBeTruthy();
    await wrap(<StatusBadge status="awaiting_payment" />);
    expect(screen.getByText('awaiting payment')).toBeTruthy();
  });
});
