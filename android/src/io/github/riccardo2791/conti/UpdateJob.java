package io.github.riccardo2791.conti;

import android.app.job.JobParameters;
import android.app.job.JobService;

/** Looks for a new version now and then, with the app closed. */
public class UpdateJob extends JobService {
    @Override
    public boolean onStartJob(JobParameters p) {
        new Thread(() -> {
            try { Update.look(getApplicationContext()); } catch (RuntimeException ignored) { } finally { jobFinished(p, false); }
        }).start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters p) { return false; }
}
