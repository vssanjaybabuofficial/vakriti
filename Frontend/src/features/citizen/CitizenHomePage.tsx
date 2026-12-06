import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { ArrowRight, FilePlus2, MessageCircle, Mic, ShieldCheck } from "lucide-react";
import { useAuth } from "../../auth/AuthContext";
import { Button, Card, Notice, QueryView, Skeleton } from "../../components/ui";
import { errorMessage } from "../../lib/format";
import { ApplicationList, ConsentForm } from "./CitizenParts";
import { CITIZEN_PURPOSES, useMyCases, useMyConsents, useOpenAssistant } from "./useCitizen";

export default function CitizenHomePage() {
  const { t } = useTranslation();
  const { me } = useAuth();
  const consents = useMyConsents();
  const cases = useMyCases();
  const open = useOpenAssistant();
  const ready = consents.isSuccess && consents.granted("assist");

  return (
    <div className="page page-narrow citizen-page">
      <header className="citizen-hello">
        <h1 className="page-title">{me?.name ? t("citizen.home.greetingName", { name: me.name }) : t("citizen.home.greeting")}</h1>
        <p className="muted">{t("citizen.home.subtitle")}</p>
      </header>

      {!me?.self_client_id && <Notice tone="warning">{t("citizen.noProfile")}</Notice>}

      {consents.isPending && !!me?.self_client_id ? (
        <Skeleton lines={2} variant="block" />
      ) : consents.isError ? (
        <QueryView query={consents}>{() => null}</QueryView>
      ) : !ready ? (
        <Card title={t("citizen.consent.title")} icon={ShieldCheck}>
          <p className="card-sub">{t("citizen.consent.intro")}</p>
          <ConsentForm
            key="first"
            current={Object.fromEntries(CITIZEN_PURPOSES.map((p) => [p, consents.granted(p)]))}
            submitLabel={t("citizen.consent.agreeStart")}
          />
        </Card>
      ) : (
        <>
          <button type="button" className="ask-card" onClick={() => open.mutate({})} disabled={open.isPending} aria-describedby="ask-body">
            <span className="ask-icon" aria-hidden><MessageCircle size={28} /></span>
            <span className="ask-text">
              <span className="ask-title">{t("citizen.home.ask")}</span>
              <span className="ask-body" id="ask-body">{t("citizen.home.askBody")}</span>
              <span className="ask-tip"><Mic aria-hidden size={16} /> {t("citizen.home.voiceTip")}</span>
            </span>
            <ArrowRight aria-hidden size={22} className="ask-arrow" />
          </button>
          {open.isError && <Notice tone="danger">{errorMessage(open.error, t("citizen.home.openFailed"))}</Notice>}
        </>
      )}

      <section className="stack-4" aria-labelledby="my-apps">
        <div className="section-head">
          <h2 id="my-apps" className="section-title">{t("citizen.home.myApplications")}</h2>
          {(cases.data?.length ?? 0) > 3 && <Link to="/my/applications" className="link">{t("citizen.home.seeAll")}</Link>}
        </div>
        <Card>
          <QueryView query={cases} skeleton={<Skeleton lines={3} />}>
            {(list) => (
              <ApplicationList
                items={list.slice(0, 3)}
                emptyAction={ready ? <Button icon={FilePlus2} onClick={() => open.mutate({ fresh: true })} loading={open.isPending}>{t("citizen.apps.start")}</Button> : undefined}
              />
            )}
          </QueryView>
        </Card>
      </section>

      <section className="stack-4" aria-labelledby="how">
        <h2 id="how" className="section-title">{t("citizen.how.title")}</h2>
        <ol className="how-steps">
          {(["tell", "docs", "approve", "submit"] as const).map((k, i) => (
            <li key={k}>
              <span className="how-num" aria-hidden>{i + 1}</span>
              <span className="how-text">
                <span className="how-title">{t(`citizen.how.${k}.title`)}</span>
                <span className="how-body">{t(`citizen.how.${k}.body`)}</span>
              </span>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
