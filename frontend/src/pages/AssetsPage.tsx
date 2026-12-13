import { PageHeader } from "@/components/Layout";
import { AssetsPanel } from "@/components/AssetsPanel";

export function AssetsPage(): JSX.Element {
  return (
    <div>
      <PageHeader
        eyebrow="Biblioteca local"
        title="Activos del estudio"
        description="Música de fondo, texturas de pergamino y sellos del canal. Todo se guarda en ./data/assets y se reutiliza entre proyectos."
      />
      <AssetsPanel />
    </div>
  );
}
