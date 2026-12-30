/// All and only the compiled, concrete modpacks must be loaded, in dependency order.
/datum/unit_test/modpack_registry

/datum/unit_test/modpack_registry/Run()
	TEST_ASSERT(SSmodpacks.initialized, "SSmodpacks is not initialized")
	var/list/loaded = SSmodpacks.loaded_modpacks
	TEST_ASSERT_EQUAL(length(loaded), length(valid_subtypesof(/datum/modpack)), "Wrong number of loaded modpacks")
	TEST_ASSERT(!length(valid_subtypesof(/datum/modpack) - loaded), "A concrete modpack is missing from the registry")
	for(var/modpack_type in loaded)
		var/datum/modpack/package = loaded[modpack_type]
		TEST_ASSERT(istype(package, /datum/modpack), "[modpack_type] is not mapped to a modpack instance")
		TEST_ASSERT_EQUAL(package.type, modpack_type, "Modpack is registered under a wrong typepath")
		TEST_ASSERT(SSmodpacks.is_loaded(modpack_type), "is_loaded() did not find [modpack_type]")
		TEST_ASSERT_EQUAL(SSmodpacks.get_modpack(modpack_type), package, "Wrong instance for [modpack_type]")

		for(var/dependency in package.dependencies)
			TEST_ASSERT(loaded.Find(dependency) && loaded.Find(dependency) < loaded.Find(modpack_type), "[dependency] must precede [modpack_type]")

	TEST_ASSERT(!SSmodpacks.is_loaded(/datum/modpack/test_fixture), "Abstract test fixture was loaded")
	TEST_ASSERT_NULL(SSmodpacks.get_modpack(/datum/modpack/test_fixture), "get_modpack() returned an abstract test fixture")

/// Synthetic types stay out of the registry.
/datum/modpack/test_fixture
	abstract_type = /datum/modpack/test_fixture
	name = "Fixture"

/datum/modpack/test_fixture/other
	abstract_type = /datum/modpack/test_fixture/other
	name = "Other fixture"

/datum/unit_test/modpack_name_validation/Run()
	var/datum/modpack/first = allocate(/datum/modpack/test_fixture)
	var/datum/modpack/second = allocate(/datum/modpack/test_fixture/other)
	var/list/packages = list()
	packages[first.type] = first
	packages[second.type] = second
	TEST_ASSERT_NULL(SSmodpacks.validate_modpacks(packages), "Distinct names were rejected")
	second.name = first.name
	TEST_ASSERT(findtext(SSmodpacks.validate_modpacks(packages), "duplicate name"), "Duplicate name was accepted")
	second.name = "   "
	TEST_ASSERT(findtext(SSmodpacks.validate_modpacks(packages), "empty name"), "Blank name was accepted")
