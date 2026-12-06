// Districts and CSC centres from GET /api/districts and GET /api/csc-centres (contract section 7). Never hard-code
// them: the lists are scoped by role (operators and officers only see their own district / centre).
import { useCallback } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { api } from "../api/endpoints";

const HOUR = 60 * 60 * 1000;

export function useDistricts(enabled = true) {
  return useQuery({ queryKey: ["districts"], queryFn: api.districts, staleTime: HOUR, enabled });
}

export function useCscCentres(district_id?: string, enabled = true) {
  return useQuery({ queryKey: ["csc-centres", district_id ?? ""], queryFn: () => api.cscCentres(district_id), staleTime: HOUR, enabled });
}

/** District name in the current language: a translated label when the app has one, else the API name, else the id. */
export function useDistrictLabel() {
  const { t } = useTranslation();
  const { data } = useDistricts();
  return useCallback(
    (id: string | null | undefined) => {
      if (!id) return "";
      const name = data?.find((d) => d.id === id)?.name;
      return t(`district.${id}`, { defaultValue: name ?? id });
    },
    [data, t],
  );
}
