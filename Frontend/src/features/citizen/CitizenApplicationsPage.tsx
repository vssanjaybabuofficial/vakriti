import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ArrowRight, FilePlus2 } from "lucide-react";
import { Button, Card, Dialog, Field, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { errorMessage } from "../../lib/format";
import { useSchemeLabels } from "../../lib/schemes";
import { ApplicationList } from "./CitizenParts";
import { useMyCases, useMyConsents, useOpenAssistant } from "./useCitizen";

export default function CitizenApplicationsPage() {
  const { t } = useTranslation();
  const cases = useMyCases();
  const consents = useMyConsents();
  const open = useOpenAssistant();
  const { schemes, schemeName } = useSchemeLabels();
  const [startOpen, setStartOpen] = useState(false);
  const [scheme, setScheme] = useState("");
  const canStart = consents.isSuccess && consents.granted("assist");

  return (
    <div className="page page-narrow citizen-page">
      <PageHeader
        title={t("citizen.apps.title")}
        description={t("citizen.apps.subtitle")}
        actions={canStart ? <Button variant="primary" icon={FilePlus2} onClick={() => setStartOpen(true)}>{t("citizen.apps.start")}</Button> : undefined}
      />
      {consents.isSuccess && !canStart && <Notice tone="info">{t("citizen.apps.needConsent")}</Notice>}
      <Card>
        <QueryView query={cases} skeleton={<Skeleton lines={4} />}>
          {(list) => <ApplicationList items={list} />}
        </QueryView>
      </Card>

      <Dialog open={startOpen} onClose={() => setStartOpen(false)} title={t("citizen.apps.startTitle")}
        footer={
          <>
            <Button variant="ghost" onClick={() => setStartOpen(false)}>{t("action.cancel")}</Button>
            <Button variant="primary" icon={ArrowRight} loading={open.isPending} onClick={() => open.mutate({ fresh: true, scheme })}>{t("citizen.apps.startGo")}</Button>
          </>
        }>
        <div className="stack-4">
          <p>{t("citizen.apps.startBody")}</p>
          <Field htmlFor="ca-scheme" label={t("client.scheme")} optional hint={t("citizen.apps.schemeHint")}>
            <select id="ca-scheme" className="input" value={scheme} onChange={(e) => setScheme(e.target.value)}>
              <option value="">{t("citizen.apps.notSure")}</option>
              {schemes.map((s) => <option key={s.code} value={s.code}>{schemeName(s.code)}</option>)}
            </select>
          </Field>
          {open.isError && <Notice tone="danger">{errorMessage(open.error, t("citizen.home.openFailed"))}</Notice>}
        </div>
      </Dialog>
    </div>
  );
}
