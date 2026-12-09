/// Checks the live modpack registry: names, dependency order, the disable rule and the lookup helpers.
/datum/unit_test/modpack_registry

/datum/unit_test/modpack_registry/Run()
	TEST_ASSERT(SSmodpacks.initialized, "SSmodpacks is not initialized")
	TEST_ASSERT(length(SSmodpacks.loaded_modpacks), "No modpacks are loaded")

	/// typepath -> position in the load order
	var/list/positions = list()
	/// name -> typepath
	var/list/types_by_name = list()
	for(var/modpack_type in SSmodpacks.loaded_modpacks)
		var/datum/modpack/package = SSmodpacks.loaded_modpacks[modpack_type]
		TEST_ASSERT(istype(package, /datum/modpack), "[modpack_type] is not mapped to a modpack instance")
		TEST_ASSERT_EQUAL(package.type, modpack_type, "Modpack is registered under a wrong typepath")
		TEST_ASSERT(istext(package.name) && length(trim(package.name)), "[modpack_type] has an empty name")
		TEST_ASSERT(!types_by_name[package.name], "[modpack_type] and [types_by_name[package.name]] share the name \"[package.name]\"")
		types_by_name[package.name] = modpack_type
		for(var/dependency_type in package.dependencies)
			TEST_ASSERT(positions[dependency_type], "[modpack_type] is loaded before its dependency [dependency_type], or the dependency is not loaded")
			var/datum/modpack/dependency = SSmodpacks.loaded_modpacks[dependency_type]
			TEST_ASSERT(package.can_disable || !dependency.can_disable, "[modpack_type] cannot be disabled, but depends on [dependency_type], which can be disabled")
		positions[modpack_type] = length(positions) + 1

	TEST_ASSERT(positions[/datum/modpack/tts], "[/datum/modpack/tts] is not loaded")
	TEST_ASSERT(positions[/datum/modpack/medical], "[/datum/modpack/medical] is not loaded")
	TEST_ASSERT(positions[/datum/modpack/tts] < positions[/datum/modpack/medical], "[/datum/modpack/tts] must be loaded before [/datum/modpack/medical]")

	TEST_ASSERT(SSmodpacks.is_loaded(/datum/modpack/tts), "is_loaded() does not report a loaded modpack")
	TEST_ASSERT_EQUAL(SSmodpacks.get_modpack(/datum/modpack/tts), SSmodpacks.loaded_modpacks[/datum/modpack/tts], "get_modpack() returned a wrong instance")
	TEST_ASSERT(!SSmodpacks.is_loaded(/datum/modpack/test_fixture/a), "Abstract test fixture modpack was loaded")
	TEST_ASSERT_NULL(SSmodpacks.get_modpack(/datum/modpack/test_fixture/a), "get_modpack() returned an abstract test fixture")

/// Checks validation and ordering of `SSmodpacks.resolve_modpack_order()` on synthetic modpacks.
/datum/unit_test/modpack_order_validation

/datum/unit_test/modpack_order_validation/Run()
	var/list/errors = list()
	// Passed in reverse order to check that the result does not depend on input order.
	var/list/ordered_types = resolve_fixtures(list(
		new_fixture(/datum/modpack/test_fixture/d, list(/datum/modpack/test_fixture/b, /datum/modpack/test_fixture/c)),
		new_fixture(/datum/modpack/test_fixture/c, list(/datum/modpack/test_fixture/a)),
		new_fixture(/datum/modpack/test_fixture/b, list(/datum/modpack/test_fixture/a)),
		new_fixture(/datum/modpack/test_fixture/a),
	), errors)
	TEST_ASSERT(!length(errors), "Valid diamond dependencies were rejected: [jointext(errors, "; ")]")
	TEST_ASSERT_EQUAL(jointext(ordered_types, ", "), "[/datum/modpack/test_fixture/a], [/datum/modpack/test_fixture/b], [/datum/modpack/test_fixture/c], [/datum/modpack/test_fixture/d]", "Wrong diamond order")

	check_rejected("Empty name", "has an empty name", list(
		new_fixture(/datum/modpack/test_fixture/a, name = "   "),
	))
	check_rejected("Duplicate name", "has a duplicate name", list(
		new_fixture(/datum/modpack/test_fixture/a),
		new_fixture(/datum/modpack/test_fixture/b, name = "Test fixture A"),
	))

	check_rejected("Missing dependency", "which is not loaded", list(
		new_fixture(/datum/modpack/test_fixture/a, list(/datum/modpack/test_fixture/b)),
	))
	check_rejected("Non-modpack dependency", "has an invalid dependency", list(
		new_fixture(/datum/modpack/test_fixture/a, list(/datum)),
	))
	check_rejected("Base modpack dependency", "has an invalid dependency", list(
		new_fixture(/datum/modpack/test_fixture/a, list(/datum/modpack)),
	))
	check_rejected("Self dependency", "depends on itself", list(
		new_fixture(/datum/modpack/test_fixture/a, list(/datum/modpack/test_fixture/a)),
	))
	check_rejected("Dependency cycle", "Dependency cycle detected", list(
		new_fixture(/datum/modpack/test_fixture/a, list(/datum/modpack/test_fixture/b)),
		new_fixture(/datum/modpack/test_fixture/b, list(/datum/modpack/test_fixture/a)),
	))
	check_rejected("Non-disableable on disableable", "cannot be disabled", list(
		new_fixture(/datum/modpack/test_fixture/a, list(/datum/modpack/test_fixture/b)),
		new_fixture(/datum/modpack/test_fixture/b, can_disable = TRUE),
	))

/// Creates a fixture modpack with the given fields. Every fixture must be passed to `resolve_fixtures()`, which deletes it.
/datum/unit_test/modpack_order_validation/proc/new_fixture(fixture_type, list/dependencies = list(), can_disable = FALSE, name)
	var/datum/modpack/fixture = new fixture_type
	if(!isnull(name))
		fixture.name = name
	fixture.dependencies = dependencies
	fixture.can_disable = can_disable
	return fixture

/// Resolves the order of `fixtures`, deletes them and returns the ordered typepaths, or null on validation errors.
/datum/unit_test/modpack_order_validation/proc/resolve_fixtures(list/datum/modpack/fixtures, list/out_errors)
	var/list/datum/modpack/ordered_fixtures = SSmodpacks.resolve_modpack_order(fixtures, out_errors)
	var/list/ordered_types
	if(ordered_fixtures)
		ordered_types = list()
		for(var/datum/modpack/fixture as anything in ordered_fixtures)
			ordered_types += fixture.type
	QDEL_LIST(fixtures)
	return ordered_types

/// Fails the test unless `fixtures` are rejected with an error containing `expected_error`.
/datum/unit_test/modpack_order_validation/proc/check_rejected(case_name, expected_error, list/datum/modpack/fixtures)
	var/list/errors = list()
	var/list/ordered_types = resolve_fixtures(fixtures, errors)
	var/joined_errors = jointext(errors, "\n")
	TEST_ASSERT(isnull(ordered_types), "[case_name]: invalid modpacks were accepted")
	TEST_ASSERT(findtext(joined_errors, expected_error), "[case_name]: expected an error containing \"[expected_error]\", got: [joined_errors || "no errors"]")

/// Synthetic modpacks for `/datum/unit_test/modpack_order_validation`. Every type is abstract, so SSmodpacks never loads them.
/datum/modpack/test_fixture
	abstract_type = /datum/modpack/test_fixture
	name = "Test fixture"

/datum/modpack/test_fixture/a
	abstract_type = /datum/modpack/test_fixture/a
	name = "Test fixture A"

/datum/modpack/test_fixture/b
	abstract_type = /datum/modpack/test_fixture/b
	name = "Test fixture B"

/datum/modpack/test_fixture/c
	abstract_type = /datum/modpack/test_fixture/c
	name = "Test fixture C"

/datum/modpack/test_fixture/d
	abstract_type = /datum/modpack/test_fixture/d
	name = "Test fixture D"
