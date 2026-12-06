import { FileText } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import type { DocumentsNeededCardData } from '@/lib/api/types';
import { colors, space } from '@/theme/tokens';

import { DocumentUploader } from '../DocumentUploader';
import { AppText } from '../ui';
import { CardShell } from './CardShell';

export function DocumentsNeededCard({ data, caseId }: { data: DocumentsNeededCardData; caseId?: string | null }) {
  const { t } = useTranslation();
  const docs = data.documents ?? [];
  const cid = data.case_id ?? caseId;
  return (
    <CardShell icon={<FileText color={colors.primary} size={24} />} title={t('cards.documents.title')} testID="card-documents">
      <AppText color={colors.muted}>{t('cards.documents.body')}</AppText>
      {docs.length === 0 ? <AppText>{t('cards.documents.none')}</AppText> : null}
      <View style={{ gap: space[4] }}>
        {docs.map((d) => (
          <View key={d.type} style={{ borderTopWidth: 1, borderTopColor: colors.line, paddingTop: space[3] }}>
            <DocumentUploader caseId={cid} docType={d.type} label={t(`docTypes.${d.type}`, { defaultValue: d.label })} />
          </View>
        ))}
      </View>
    </CardShell>
  );
}
