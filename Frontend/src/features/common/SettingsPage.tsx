import { useMutation } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Languages, LogOut, UserRound } from "lucide-react";
import { api } from "../../api/endpoints";
import type { Lang } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Button, Card, Mono, Notice, PageHeader } from "../../components/ui";
import { LanguageSwitcher } from "../../layout/LanguageSwitcher";
import { errorMessage } from "../../lib/format";
import { FIREBASE_ENABLED, MOCK_API } from "../../config";

export default function SettingsPage() {
  const { t } = useTranslation();
  const { me, signOut } = useAuth();
  const save = useMutation({ mutationFn: (language: Lang) => api.updateMe({ language }) });
  return (
    <div className="page page-narrow">
      <PageHeader title={t("settings.title")} />
      <div className="stack-6">
        <Card title={t("settings.language")} icon={Languages}>
          <p className="card-sub">{t("settings.languageHelp")}</p>
          <LanguageSwitcher onChange={(l) => save.mutate(l as Lang)} />
          {save.isSuccess && <Notice tone="success">{t("settings.saved")}</Notice>}
          {save.isError && <Notice tone="warning">{errorMessage(save.error, t("settings.saveFailed"))}</Notice>}
        </Card>
        <Card title={t("settings.account")} icon={UserRound}>
          <dl className="kv">
            <div className="kv-row"><dt>{t("settings.name")}</dt><dd>{me?.name ?? "—"}</dd></div>
            <div className="kv-row"><dt>{t("settings.email")}</dt><dd>{me?.email ?? "—"}</dd></div>
            <div className="kv-row"><dt>{t("settings.role")}</dt><dd>{me ? t(`role.${me.role}`) : "—"}</dd></div>
            {me?.csc_id && <div className="kv-row"><dt>{t("settings.centre")}</dt><dd><Mono>{me.csc_id}</Mono></dd></div>}
            {me?.district_id && <div className="kv-row"><dt>{t("settings.district")}</dt><dd><Mono>{me.district_id}</Mono></dd></div>}
            <div className="kv-row"><dt>{t("settings.signInMethod")}</dt><dd>{MOCK_API ? t("settings.mock") : FIREBASE_ENABLED ? t("settings.firebase") : t("settings.dev")}</dd></div>
          </dl>
          <Button icon={LogOut} onClick={() => void signOut()}>{t("action.signOut")}</Button>
        </Card>
      </div>
    </div>
  );
}
