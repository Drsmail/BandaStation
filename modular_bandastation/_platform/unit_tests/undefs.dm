// Undefines the macros restored by `defines.dm`, matching upstream `code/modules/unit_tests/_unit_tests.dm`.
#if defined(UNIT_TESTS) || defined(SPACEMAN_DMM)
#undef TEST_ASSERT
#undef TEST_ASSERT_EQUAL
#undef TEST_ASSERT_NOTEQUAL
#endif
