/* HypnoJam CLAP robustness fuzz (see ../../the-hypnotizer-daw/tests/clap_fuzz_body.h). From native/hypnojam:
 *   cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include tests/test_hypnojam_clap_fuzz.c -o /tmp/fz -lm && /tmp/fz
 * (add -g -O1 -fsanitize=address,undefined to catch memory errors / UB as well) */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#ifdef __APPLE__
#undef __APPLE__ /* no Cocoa GUI in the test build */
#endif
#include "hx_hypnojam_clap.c"
/* never attach to a real MRT3 daemon's shared memory from a test */
#define CLAP_FUZZ_SETUP() setenv("HYPNOMIX_MRT3_SHM", "/hj_fuzz_no_daemon", 1)
#include "../../the-hypnotizer-daw/tests/clap_fuzz_body.h"
