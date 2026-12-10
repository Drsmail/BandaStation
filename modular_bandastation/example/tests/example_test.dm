/// Checks that the example modpack is loaded and its reference component handles signals.
/datum/unit_test/example_modpack

/datum/unit_test/example_modpack/Run()
	TEST_ASSERT(SSmodpacks.is_loaded(/datum/modpack/example), "Example modpack is not loaded")
	var/datum/target = allocate(/datum)
	var/datum/component/example_ping_counter/counter = target.AddComponent(/datum/component/example_ping_counter)
	SEND_SIGNAL(target, COMSIG_EXAMPLE_PING)
	TEST_ASSERT_EQUAL(counter.ping_count, EXAMPLE_PING_INCREMENT, "Example ping counter did not increment on signal")
