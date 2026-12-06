import { useQueryClient } from '@tanstack/react-query';

import { ApplicationList } from '@/components/ApplicationList';
import { Screen } from '@/components/Screen';
import { useMyCases } from '@/lib/hooks';

export default function Applications() {
  const qc = useQueryClient();
  const cases = useMyCases();
  return (
    <Screen edges={[]} refreshing={cases.isRefetching} onRefresh={() => qc.invalidateQueries({ queryKey: ['cases'] })}>
      <ApplicationList />
    </Screen>
  );
}
