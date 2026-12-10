/**
 * # Example Ping Counter
 *
 * Minimal non-gameplay reference component used to demonstrate signals,
 * modpack-local defines, and modular unit tests without polluting admin spawn lists.
 */
/datum/component/example_ping_counter
	/// Number of times COMSIG_EXAMPLE_PING has been received from parent.
	var/ping_count = 0

/datum/component/example_ping_counter/Initialize()
	RegisterSignal(parent, COMSIG_EXAMPLE_PING, PROC_REF(on_ping))

/**
 * Increments [ping_count] when [COMSIG_EXAMPLE_PING] is sent on [parent].
 */
/datum/component/example_ping_counter/proc/on_ping(datum/source)
	SIGNAL_HANDLER
	ping_count += EXAMPLE_PING_INCREMENT
