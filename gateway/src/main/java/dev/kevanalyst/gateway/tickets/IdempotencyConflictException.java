package dev.kevanalyst.gateway.tickets;

/** The same Idempotency-Key was sent with a different body: a client bug, never a retry. */
public class IdempotencyConflictException extends RuntimeException {

    public IdempotencyConflictException(String key) {
        super("Idempotency-Key '" + key + "' was already used for a different ticket.");
    }
}
