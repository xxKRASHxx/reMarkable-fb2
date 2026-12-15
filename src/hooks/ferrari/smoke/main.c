#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>
#include "xovi.h"

/* Avoid stdio against Qt's redirected stdout; journal + a marker file. */
void _xovi_construct(void)
{
	char buf[64];
	int n;
	int fd;

	n = snprintf(buf, sizeof(buf), "FB2_XOVI_SMOKE pid=%d\n", (int)getpid());
	if (n > 0) {
		write(STDERR_FILENO, buf, (size_t)n);
		fd = open("/tmp/fb2-xovi-smoke.marker", O_WRONLY | O_CREAT | O_TRUNC, 0644);
		if (fd >= 0) {
			write(fd, buf, (size_t)n);
			close(fd);
		}
	}
}
