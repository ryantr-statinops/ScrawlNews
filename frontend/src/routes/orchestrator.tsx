import { Button, Card, Group, Stack, Text } from "@mantine/core";
import { ExternalLink } from "lucide-react";
import { PageHeader } from "../components/ui/PageHeader";

export const DAGSTER_UI_URL = "http://localhost:6768";

export function OrchestratorPage() {
  return (
    <div>
      <PageHeader title="Orchestrator" description="Dagster shadow operations UI" />
      <Card shadow="sm" withBorder>
        <Stack gap="sm">
          <Text size="sm">
            Dagster webserver runs separately in the Docker Compose stack on port 6768 for asset graph, runs, logs, and shadow metadata inspection.
          </Text>
          <Group>
            <Button
              component="a"
              href={DAGSTER_UI_URL}
              target="_blank"
              rel="noreferrer"
              rightSection={<ExternalLink size={16} />}
            >
              Open Dagster UI
            </Button>
          </Group>
        </Stack>
      </Card>
    </div>
  );
}
