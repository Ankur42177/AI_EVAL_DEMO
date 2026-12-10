package dev.kevanalyst.gateway.tickets;

import java.util.List;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * The ticket system API. 201 = created, 200 = a replay of an earlier request with the same
 * Idempotency-Key (same ticket returned), 409 = that key was used for a different ticket.
 */
@RestController
@RequestMapping("/tickets")
public class TicketController {

    private final TicketStore store;

    public TicketController(TicketStore store) {
        this.store = store;
    }

    @PostMapping
    public ResponseEntity<Ticket> create(@RequestHeader("Idempotency-Key") @NotBlank @Size(max = 200) String key,
                                         @Valid @RequestBody CreateTicketRequest request) {
        TicketStore.Result result = store.create(request, key);
        return ResponseEntity.status(result.created() ? HttpStatus.CREATED : HttpStatus.OK).body(result.ticket());
    }

    @GetMapping
    public List<Ticket> list() {
        return store.list();
    }
}
