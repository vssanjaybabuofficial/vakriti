import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Languages, LogOut, ShieldCheck, UserRound } from "lucide-react";
import { api } from "../../api/endpoints";
import type { Lang } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Button, Card, Notice, PageHeader, QueryView, Skeleton } from "../../components/ui";
import { LanguageSwitcher } from "../../layout/LanguageSwitcher";
import { errorMessage, maskPhone } from "../../lib/format";
import { PortalLinkCard } from "../csc/ClientProfilePage";
import { ConsentForm } from "./CitizenParts";
import { CITIZEN_PURPOSES, useMyConsents } from "./useCitizen";

export default function CitizenProfilePage() {
  const { t } = useTranslation();
  const { me, signOut, refreshMe } = useAuth();
  const consents = useMyConsents();
  const save = useMutation({
    mutationFn: (language: Lang) => api.updateMe({ language }),
    onSuccess: () => void refreshMe().catch(() => undefined),
  });

  return (
    <div className="page page-narrow citizen-page">
      <PageHeader title={t("citizen.profile.title")} />
      <div className="stack-6">
        <Card title={t("settings.account")} icon={UserRound}>
          <dl className="kv">
            <div className="kv-row"><dt>{t("settings.name")}</dt><dd>{me?.name ?? "—"}</dd></div>
            <div className="kv-row"><dt>{t("citizen.profile.mobile")}</dt><dd>{maskPhone(me?.phone) || "—"}</dd></div>
          </dl>
        </Card>

        <Card title={t("settings.language")} icon={Languages}>
          <p className="card-sub">{t("citizen.profile.languageHelp")}</p>
          <LanguageSwitcher onChange={(l) => save.mutate(l as Lang)} />
          {save.isSuccess && <Notice tone="success">{t("settings.saved")}</Notice>}
          {save.isError && <Notice tone="warning">{errorMessage(save.error, t("settings.saveFailed"))}</Notice>}
        </Card>

        <Card title={t("citizen.consent.title")} icon={ShieldCheck} id="consent">
          <p className="card-sub">{t("citizen.consent.profileIntro")}</p>
          <QueryView query={consents} skeleton={<Skeleton lines={3} />}>
            {() => (
              <ConsentForm
                key={JSON.stringify(consents.latest)}
                current={Object.fromEntries(CITIZEN_PURPOSES.map((p) => [p, consents.granted(p)]))}
              />
            )}
          </QueryView>
        </Card>

        {me?.self_client_id && <PortalLinkCard clientId={me.self_client_id} returnTo="/my/profile" citizen />}

        <Card>
          <Button icon={LogOut} onClick={() => void signOut()}>{t("action.signOut")}</Button>
        </Card>
      </div>
    </div>
  );
}
