package dev.kevanalyst.gateway.ask;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

/**
 * The public request body. Bean Validation rejects bad input at the edge (400) before any
 * model call is paid for. Python counterpart: the AskRequest Pydantic model in api.py.
 */
public record AskRequest(
        @NotBlank @Size(max = 4000) String question,
        @JsonProperty("thread_id") @Pattern(regexp = "[A-Za-z0-9_.:-]{1,100}") String threadId) {
}
