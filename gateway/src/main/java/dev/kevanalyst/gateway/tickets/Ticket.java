package dev.kevanalyst.gateway.tickets;

import java.time.Instant;

/** A remediation ticket. A record: immutable data with equals/hashCode/toString for free. */
public record Ticket(String id, String cveId, String summary, String idempotencyKey, Instant createdAt) {
}
