import { PageHeader } from "../components/ui/PageHeader";
import { SourceManager } from "../components/SourceManager";

export function SourcesPage() {
  return (
    <div>
      <PageHeader title="Sources" description="Manage RSS/Atom news sources and test feed connectivity" />
      <SourceManager />
    </div>
  );
}
