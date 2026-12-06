import { CheckCircle2, CircleHelp, XCircle } from 'lucide-react-native';
import { useTranslation } from 'react-i18next';
import { View } from 'react-native';

import type { EligibilityCardData } from '@/lib/api/types';
import { normalizeDoc, normalizeRule, useSchemeName } from '@/lib/schemes';
import { colors, space } from '@/theme/tokens';

import { AppText, Badge, RuleChip } from '../ui';
import { Bullet, CardShell } from './CardShell';

export function EligibilityCard({ data }: { data: EligibilityCardData }) {
  const { t } = useTranslation();
  const scheme = useSchemeName(data.scheme);
  const outcome = data.outcome;
  const eligible = outcome === 'eligible';
  const ineligible = outcome === 'ineligible';
  const cited = (data.cited_rules ?? []).map(normalizeRule).filter((r) => r.id);
  const failed = (data.failed_rules ?? []).map(normalizeRule).filter((r) => r.id);
  const missing = (data.missing_documents ?? []).map(normalizeDoc);

  const icon = eligible ? (
    <CheckCircle2 color={colors.success} size={24} />
  ) : ineligible ? (
    <XCircle color={colors.danger} size={24} />
  ) : (
    <CircleHelp color={colors.infoInk} size={24} />
  );

  return (
    <CardShell icon={icon} title={t('cards.eligibility.title', { scheme })} testID="card-eligibility">
      <Badge
        tone={eligible ? 'success' : ineligible ? 'danger' : 'info'}
        label={
          eligible
            ? t('cards.eligibility.eligible')
            : ineligible
              ? t('cards.eligibility.ineligible')
              : t('cards.eligibility.needsInfo')
        }
      />

      <View style={{ gap: space[2] }}>
        <AppText variant="label" color={colors.muted}>
          {t('cards.eligibility.why')}
        </AppText>
        {failed.length > 0
          ? failed.map((r) => (
              <View key={`f-${r.id}`} style={{ gap: space[1] }}>
                <RuleChip id={r.id} failed />
                {r.text ? <AppText>{r.text}</AppText> : null}
              </View>
            ))
          : null}
        {cited.length > 0 ? (
          <View style={{ gap: space[1] }}>
            {failed.length > 0 ? (
              <AppText variant="small" color={colors.muted}>
                {t('cards.eligibility.rulesChecked')}
              </AppText>
            ) : null}
            <View
              style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space[2] }}
              accessible
              accessibilityLabel={t('cards.eligibility.rulesA11y', { rules: cited.map((r) => r.id).join(', ') })}
            >
              {cited.map((r) => (
                <RuleChip key={`c-${r.id}`} id={r.id} />
              ))}
            </View>
            {cited.filter((r) => r.text).map((r) => (
              <AppText key={`ct-${r.id}`} variant="small" color={colors.muted}>
                {r.id}: {r.text}
              </AppText>
            ))}
          </View>
        ) : null}
        {cited.length === 0 && failed.length === 0 ? (
          <AppText color={colors.muted}>{t('cards.eligibility.noRules')}</AppText>
        ) : null}
      </View>

      {missing.length > 0 ? (
        <View style={{ gap: space[1] }}>
          <AppText variant="label" color={colors.muted}>
            {t('cards.eligibility.missingDocs')}
          </AppText>
          {missing.map((d) => (
            <Bullet key={d.type}>{t(`docTypes.${d.type}`, { defaultValue: d.label })}</Bullet>
          ))}
        </View>
      ) : null}
    </CardShell>
  );
}
