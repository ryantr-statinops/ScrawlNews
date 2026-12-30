import { Table } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { fetchRuns } from "../lib/api";
import { PageHeader } from "../components/ui/PageHeader";
import { LoadingState } from "../components/ui/LoadingState";
import { ErrorState } from "../components/ui/ErrorState";
import { EmptyState } from "../components/ui/EmptyState";
import { StatusBadge } from "../components/ui/StatusBadge";
import type { PipelineRun } from "../types/api";

export function FailuresPage() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["runs"],
    queryFn: fetchRuns,
    refetchInterval: 5000,
  });

  const failedRuns: PipelineRun[] = (data?.runs ?? []).filter((run) => run.status === "failed");

  return (
    <div>
      <PageHeader title="Failures" description="Failed pipeline runs and error details" />
      {isLoading ? <LoadingState /> : null}
      {error ? <ErrorState message={(error as Error).message} /> : null}
      {!isLoading && !error && failedRuns.length === 0 ? <EmptyState message="No failed runs" /> : null}
      {failedRuns.length > 0 ? (
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>ID</Table.Th>
              <Table.Th>Status</Table.Th>
              <Table.Th>Started</Table.Th>
              <Table.Th>Error</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {failedRuns.map((run) => (
              <Table.Tr key={run.id}>
                <Table.Td style={{ fontFamily: "monospace" }}>{run.id.slice(0, 8)}</Table.Td>
                <Table.Td>
                  <StatusBadge status={run.status} />
                </Table.Td>
                <Table.Td>{run.started_at ? new Date(run.started_at).toLocaleString() : "-"}</Table.Td>
                <Table.Td>{run.error ?? "-"}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      ) : null}
    </div>
  );
}
