import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";

export function NotFoundPage() {
  const navigate = useNavigate();
  const { t } = useTranslation();
  return (
    <div className="flex min-h-[50vh] items-center justify-center p-4">
      <Card className="w-full max-w-md text-center">
        <CardHeader>
          <CardTitle>{t("common.not_found.title")}</CardTitle>
          <CardDescription>{t("common.not_found.description")}</CardDescription>
        </CardHeader>
        <CardFooter className="justify-center gap-2">
          <Button asChild>
            <Link to="/">{t("common.not_found.back_to_dashboard")}</Link>
          </Button>
          <Button variant="outline" onClick={() => navigate(-1)}>
            {t("common.not_found.go_back")}
          </Button>
        </CardFooter>
      </Card>
    </div>
  );
}
