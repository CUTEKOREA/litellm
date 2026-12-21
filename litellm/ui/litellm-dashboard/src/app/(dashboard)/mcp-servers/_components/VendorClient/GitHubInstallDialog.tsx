import React from "react";
import { useTranslation } from "react-i18next";
import { buttonVariants } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";

type InstallProps = { installUrl: string; open: boolean; onClose: () => void };

export const GitHubInstallDialog: React.FC<InstallProps> = ({ installUrl, open, onClose }) => {
  const { t } = useTranslation();
  const fallback = React.useRef<HTMLAnchorElement>(null);
  const label = t("mcpServers.vendorClient.github.install");
  const destination = { href: installUrl, target: "_blank", rel: "noreferrer" };
  return (
    <>
      {!open && (
        <div className="flex">
          <a ref={fallback} className={buttonVariants({ variant: "outline" })} {...destination}>
            {label}
          </a>
        </div>
      )}
      <Dialog open={open} onOpenChange={(value) => !value && onClose()}>
        <DialogContent className="sm:max-w-xl" finalFocus={fallback}>
          <DialogHeader>
            <DialogTitle>{label}</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">{t("mcpServers.vendorClient.github.installDescription")}</p>
          <a className={buttonVariants()} {...destination}>
            {label}
          </a>
        </DialogContent>
      </Dialog>
    </>
  );
};
