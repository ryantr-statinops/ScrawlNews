import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Button, Card, Code, Group, SegmentedControl, Stack, Text } from "@mantine/core";
import { PageHeader } from "../components/ui/PageHeader";
import { LoadingState } from "../components/ui/LoadingState";
import { ErrorState } from "../components/ui/ErrorState";
import { PipelineTab } from "../features/analytics/PipelineTab";
import type { AnalyticsFiltersState, AnalyticsWindow } from "../features/analytics/types";

async function fetchPrometheusMetrics(): Promise<string> {
  const response = await fetch("/metrics");
  const text = await response.text();
  if (!response.ok) {
    throw new Error(text.trim() || `Metrics request failed: ${response.status}`);
  }
  return text;
}

export function TelemetryPage() {
  const [window, setWindow] = useState<AnalyticsWindow>("7d");
  const filters: AnalyticsFiltersState = {
    window,
    category: null,
    sourceId: null,
    provider: null,
    model: null,
  };
  const metricsQuery = useQuery({
    queryKey: ["metrics"],
    queryFn: fetchPrometheusMetrics,
  });

  return (
    <Stack gap="md">
      <Group justify="space-between" align="start" wrap="wrap">
        <PageHeader title="Telemetry" description="Pipeline stage analytics and Prometheus metrics" />
        <SegmentedControl
          aria-label="Telemetry window"
          value={window}
          onChange={(value) => setWindow(value as AnalyticsWindow)}
          data={["1h", "24h", "7d", "30d"]}
        />
      </Group>
      <PipelineTab filters={filters} />
      <Card shadow="sm" withBorder>
        <Group justify="space-between" mb="xs">
          <Text fw={600}>Prometheus metrics (/metrics)</Text>
          <Button size="xs" variant="light" onClick={() => metricsQuery.refetch()} loading={metricsQuery.isFetching}>
            Refresh
          </Button>
        </Group>
        {metricsQuery.isLoading ? <LoadingState /> : null}
        {metricsQuery.error ? <ErrorState message={(metricsQuery.error as Error).message} /> : null}
        {metricsQuery.data ? <Code block>{metricsQuery.data}</Code> : null}
      </Card>
    </Stack>
  );
}
