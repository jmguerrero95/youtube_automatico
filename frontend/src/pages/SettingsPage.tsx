import { PageHeader } from "@/components/Layout";
import { SettingsPanel } from "@/components/SettingsPanel";

export function SettingsPage(): JSX.Element {
  return (
    <div>
      <PageHeader
        eyebrow="Preferencias"
        title="Configuración"
        description="Credenciales, cuota diaria, voz neuronal, estilo visual y mezcla final. Los secretos se almacenan en SQLite y se muestran siempre enmascarados."
      />
      <SettingsPanel />
    </div>
  );
}
