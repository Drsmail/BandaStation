/// Checks that the example modpack is loaded and its wall uses the modpack define.
/datum/unit_test/example_modpack

/datum/unit_test/example_modpack/Run()
	TEST_ASSERT(SSmodpacks.is_loaded(/datum/modpack/example), "Example modpack is not loaded")
	var/turf/closed/wall/example/wall_type = /turf/closed/wall/example
	TEST_ASSERT_EQUAL(initial(wall_type.name), EXAMPLE_WALL_NAME, "Example wall has a wrong name")
