package dev.kevanalyst.gateway.ask;

import java.util.Map;

import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

/** A human's decision on a paused create_ticket call: approve, edit (with args) or reject. */
public record DecisionRequest(
        @NotNull @Pattern(regexp = "approve|edit|reject") String decision,
        Map<String, Object> args,
        @Size(max = 500) String message) {
}
