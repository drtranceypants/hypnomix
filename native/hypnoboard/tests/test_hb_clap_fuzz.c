/* HypnoBoard CLAP robustness fuzz (see ../../the-hypnotizer-daw/tests/clap_fuzz_body.h). From native/hypnoboard:
 *   cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include tests/test_hb_clap_fuzz.c -o /tmp/fz -lm && /tmp/fz
 * (add -g -O1 -fsanitize=address,undefined to catch memory errors / UB as well) */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#ifdef __APPLE__
#undef __APPLE__ /* no Cocoa GUI in the test build */
#endif
#include "hb_clap.c"
#include "../../the-hypnotizer-daw/tests/clap_fuzz_body.h"
