package dev.kevanalyst.gateway.tickets;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.Clock;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import dev.kevanalyst.gateway.config.GatewayProperties;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;

/**
 * Tickets in one local JSON file: the "ticket system" the agent's create_ticket tool writes to.
 *
 * <p>Idempotency: every create carries a client-chosen key (the agent uses its tool-call id).
 * Same key + same body = return the original ticket (a retry). Same key + different body = 409.
 * This is how Stripe-style APIs make "create" safe to retry over an unreliable network.
 *
 * <p>Production note: a JSON file + synchronized only works for one process. Real systems keep
 * the key in a database with a UNIQUE constraint so two replicas cannot both insert.
 */
@Component
public class TicketStore {

    public record Result(Ticket ticket, boolean created) {
    }

    private final Path path;
    private final ObjectMapper json;
    private final Clock clock;

    @Autowired
    public TicketStore(GatewayProperties properties, ObjectMapper json) {
        this(Path.of(properties.ticketsPath()), json, Clock.systemUTC());
    }

    public TicketStore(Path path, ObjectMapper json, Clock clock) {
        this.path = path;
        this.json = json;
        this.clock = clock;
    }

    public synchronized Result create(CreateTicketRequest request, String idempotencyKey) {
        List<Ticket> tickets = new ArrayList<>(list());
        for (Ticket t : tickets) {
            if (t.idempotencyKey().equals(idempotencyKey)) {
                if (!t.cveId().equals(request.cveId()) || !t.summary().equals(request.summary())) {
                    throw new IdempotencyConflictException(idempotencyKey);
                }
                return new Result(t, false);
            }
        }
        Ticket ticket = new Ticket("TCK-" + UUID.randomUUID().toString().substring(0, 8),
                request.cveId(), request.summary(), idempotencyKey, Instant.now(clock));
        tickets.add(ticket);
        write(tickets);
        return new Result(ticket, true);
    }

    public synchronized List<Ticket> list() {
        if (!Files.exists(path)) {
            return List.of();
        }
        try {
            return json.readValue(path.toFile(), new TypeReference<List<Ticket>>() { });
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    private void write(List<Ticket> tickets) {
        try {
            Path parent = path.toAbsolutePath().getParent();
            Files.createDirectories(parent);
            // Write to a temp file, then rename: a crash mid-write never leaves half a JSON file.
            Path tmp = Files.createTempFile(parent, "tickets", ".json");
            json.writerWithDefaultPrettyPrinter().writeValue(tmp.toFile(), tickets);
            Files.move(tmp, path, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }
}
