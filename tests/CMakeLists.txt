# Tests use ${Python3_EXECUTABLE}, not Python3::Interpreter: CMake would prepend
# CMAKE_CROSSCOMPILING_EMULATOR to an executable target, so Python itself would
# run under the emulator. Only projectorrays is meant to run there (--wrapper).
set(RUN_TESTS "${CMAKE_CURRENT_SOURCE_DIR}/run_tests.py")
set(INPUT_EXTENSIONS .dir .dxr .dcr .cst .cxt .cct)

add_test(NAME harness-self-test
	COMMAND "${Python3_EXECUTABLE}" -m unittest discover -s "${CMAKE_CURRENT_SOURCE_DIR}" -p harness_test.py
)
add_test(NAME case-format
	COMMAND "${Python3_EXECUTABLE}" "${RUN_TESTS}" --check-cases --root "${CMAKE_CURRENT_SOURCE_DIR}"
)

# Adds one test per input file under <root>/cases/<case>/files/<group>/.
function(add_input_tests root name_prefix)
	file(GLOB inputs CONFIGURE_DEPENDS "${root}/cases/*/files/*/*")
	foreach(input IN LISTS inputs)
		if(IS_DIRECTORY "${input}")
			continue()
		endif()
		get_filename_component(extension "${input}" LAST_EXT)
		string(TOLOWER "${extension}" extension)
		if(NOT extension IN_LIST INPUT_EXTENSIONS)
			continue()
		endif()

		# <root>/cases/<case>/files/<group>/<file> -> <case>/<group>/<file>
		get_filename_component(file_name "${input}" NAME)
		get_filename_component(group_dir "${input}" DIRECTORY)
		get_filename_component(group "${group_dir}" NAME)
		get_filename_component(files_dir "${group_dir}" DIRECTORY)
		get_filename_component(case_dir "${files_dir}" DIRECTORY)
		get_filename_component(case_name "${case_dir}" NAME)

		set(command "${Python3_EXECUTABLE}" "${RUN_TESTS}"
			--projectorrays "$<TARGET_FILE:projectorrays>"
			--input "${input}"
		)
		if(CMAKE_CROSSCOMPILING_EMULATOR)
			# Quote each part so the runner can split them like a shell.
			list(JOIN CMAKE_CROSSCOMPILING_EMULATOR "\" \"" wrapper)
			list(APPEND command --wrapper "\"${wrapper}\"")
		endif()
		add_test(NAME "${name_prefix}${case_name}/${group}/${file_name}" COMMAND ${command})
	endforeach()
endfunction()

add_input_tests("${CMAKE_CURRENT_SOURCE_DIR}" "")

# The default corpus is the tests/data submodule (the ProjectorRays-tests repo).
if(NOT PROJECTORRAYS_TEST_CORPUS AND EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/data/cases")
	set(PROJECTORRAYS_TEST_CORPUS "${CMAKE_CURRENT_SOURCE_DIR}/data")
endif()
if(NOT PROJECTORRAYS_TEST_CORPUS AND EXISTS "${PROJECT_SOURCE_DIR}/.gitmodules")
	file(READ "${PROJECT_SOURCE_DIR}/.gitmodules" gitmodules)
	if(gitmodules MATCHES "path = tests/data")
		message(WARNING "tests/data/cases is missing, so the corpus tests are left out. "
			"Check out the test-data submodule: git submodule update --init tests/data")
	endif()
endif()
if(PROJECTORRAYS_TEST_CORPUS)
	add_test(NAME corpus-case-format
		COMMAND "${Python3_EXECUTABLE}" "${RUN_TESTS}" --check-cases --root "${PROJECTORRAYS_TEST_CORPUS}"
	)
	if(EXISTS "${PROJECTORRAYS_TEST_CORPUS}/inventory")
		add_test(NAME inventory-format
			COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/coverage.py" --check-format --root "${PROJECTORRAYS_TEST_CORPUS}"
		)
	endif()
	add_input_tests("${PROJECTORRAYS_TEST_CORPUS}" "corpus/")
endif()
