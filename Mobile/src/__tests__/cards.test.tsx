import { onlineManager, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import * as WebBrowser from 'expo-web-browser';
import type { ReactNode } from 'react';

import { CardRenderer } from '@/components/cards/CardRenderer';
import { StatusBadge } from '@/components/StatusBadge';
import type { ChatCard } from '@/lib/api/types';
import { setToken } from '@/lib/auth/session';
import '@/lib/i18n';

// RNTL 14: render and fireEvent are async.
function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, enabled: false, gcTime: Infinity } } });
  clients.push(qc);
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

const clients: QueryClient[] = [];
afterEach(() => {
  clients.splice(0).forEach((c) => c.clear());
});
afterAll(() => {
  onlineManager.setEventListener(() => () => {});
});

const fetchMock = jest.fn();
beforeEach(() => {
  fetchMock.mockReset();
  global.fetch = fetchMock as unknown as typeof fetch;
});

const cards: ChatCard[] = [
  {
    type: 'eligibility',
    data: {
      scheme: 'DEP',
      outcome: 'ineligible',
      cited_rules: ['DEP-R1', { id: 'DEP-R3', text: 'Income at most 1,00,000' }],
      failed_rules: [{ id: 'DEP-R2', reason: 'Age is below 60' }],
      missing_documents: [{ type: 'doc_age_proof', label: 'Age proof' }],
    },
  },
  { type: 'documents_needed', data: { documents: [{ type: 'doc_aadhaar', label: 'Aadhaar' }] } },
  {
    type: 'approval',
    data: {
      proposal_id: 'P1',
      scheme: 'DHAS',
      fields: [
        { key: 'beneficiary_name', label: 'Patient Name', value: 'Murugesan' },
        { key: 'claim_amount', label: 'Claim Amount (Rs)', value: '90000' },
      ],
      left_for_citizen: ['Submit on the portal'],
      readback: 'Patient Murugesan…',
    },
  },
  { type: 'draft_saved', data: { draft_ref: 'DRF-8K2M4Q1Z', portal_url: 'http://portal/my/applications/DRF-8K2M4Q1Z', left_for_citizen: ['Pay ₹60', 'Submit'] } },
  { type: 'hold', data: { reason: 'Same document used in another application' } },
  { type: 'link_portal', data: {} },
  { type: 'info', data: { text: 'Office hours are 10 to 5.' } },
];

describe('assistant cards', () => {
  it.each(cards.map((c) => [c.type, c] as const))('renders %s', async (_type, card) => {
    const r = await wrap(<CardRenderer card={card} caseId="CASE1" />);
    expect(r.toJSON()).toBeTruthy();
  });

  it('eligibility shows why: rule IDs, failed rule reason and missing documents', async () => {
    await wrap(<CardRenderer card={cards[0]} />);
    expect(screen.getByText('Not eligible now')).toBeTruthy();
    expect(screen.getByText('Why')).toBeTruthy();
    expect(screen.getByText('DEP-R2')).toBeTruthy();
    expect(screen.getByText('Age is below 60')).toBeTruthy();
    expect(screen.getByText('DEP-R1')).toBeTruthy();
    expect(screen.getByText('Age proof')).toBeTruthy();
  });

  it('documents card offers Take photo and Upload PDF', async () => {
    await wrap(<CardRenderer card={cards[1]} caseId="CASE1" />);
    expect(screen.getByRole('button', { name: 'Take photo' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Upload PDF' })).toBeTruthy();
  });

  it('approval card lists fields, left-for-you, and confirms via the API', async () => {
    await setToken('tok');
    fetchMock.mockResolvedValue({ ok: true, status: 200, text: async () => '{}' });
    await wrap(<CardRenderer card={cards[2]} />);
    expect(screen.getByText('Murugesan')).toBeTruthy();
    expect(screen.getByText('Left for you to do')).toBeTruthy();
    expect(screen.getByText('Submit on the portal')).toBeTruthy();
    await fireEvent.press(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(screen.getByText('Approved')).toBeTruthy());
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/api\/proposals\/P1\/confirm$/);
    expect(JSON.parse(init.body)).toEqual({ confirmed: true });
    expect(init.headers.Authorization).toBe('Bearer tok');
  });

  it('approval card sends corrections', async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 200, text: async () => '{}' });
    await wrap(<CardRenderer card={cards[2]} />);
    await fireEvent.press(screen.getByRole('button', { name: 'Correct' }));
    await fireEvent.changeText(screen.getByLabelText('Claim Amount (Rs)'), '80000');
    await fireEvent.press(screen.getByRole('button', { name: 'Approve with my changes' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ confirmed: true, corrections: { claim_amount: '80000' } });
  });

  it('draft saved card opens the portal in the browser', async () => {
    await wrap(<CardRenderer card={cards[3]} />);
    expect(screen.getByText('DRF-8K2M4Q1Z')).toBeTruthy();
    await fireEvent.press(screen.getByRole('button', { name: 'Open portal to finish' }));
    expect(WebBrowser.openBrowserAsync).toHaveBeenCalledWith('http://portal/my/applications/DRF-8K2M4Q1Z', expect.anything());
  });

  it('hold card is worded as a manual check, not an accusation', async () => {
    await wrap(<CardRenderer card={cards[4]} />);
    expect(screen.getByText('Needs a manual check')).toBeTruthy();
    expect(screen.getByText(/not a complaint against you/)).toBeTruthy();
  });

  it('unknown card types render nothing', async () => {
    const r = await wrap(<CardRenderer card={{ type: 'mystery', data: {} } as unknown as ChatCard} />);
    expect(r.toJSON()).toBeNull();
  });

  it('status badge shows text, not colour alone', async () => {
    await wrap(<StatusBadge status="on_hold_review" />);
    expect(screen.getByText('Needs a manual check')).toBeTruthy();
  });
});
