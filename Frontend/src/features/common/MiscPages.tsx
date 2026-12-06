import { useTranslation } from "react-i18next";
import { Compass, LogOut, Smartphone } from "lucide-react";
import { useAuth } from "../../auth/AuthContext";
import { homePath } from "../../auth/guards";
import { Button, ButtonLink, EmptyState } from "../../components/ui";

export function NotFoundPage() {
  const { t } = useTranslation();
  const { me } = useAuth();
  return (
    <div className="page page-narrow">
      <EmptyState icon={Compass} title={t("notFound.title")} action={<ButtonLink to={me ? homePath(me.role) : "/login"} variant="primary">{t("notFound.home")}</ButtonLink>}>
        {t("notFound.body")}
      </EmptyState>
    </div>
  );
}

export function NoAccessPage() {
  const { t } = useTranslation();
  const { signOut } = useAuth();
  return (
    <div className="auth-page">
      <main id="main" className="auth-card">
        <EmptyState icon={Smartphone} title={t("noAccess.title")} action={<Button icon={LogOut} onClick={() => void signOut()}>{t("action.signOut")}</Button>}>
          {t("noAccess.body")}
        </EmptyState>
      </main>
    </div>
  );
}
