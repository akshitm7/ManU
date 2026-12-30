# Concepts used in this project

What each idea means in simple words, where this app uses it, and why it matters in data and machine learning.
Updated with every stage. **Covers all four stages.**

[Predicting matches](#predicting-matches) · [Simulating the season](#simulating-the-season) ·
[Rating players](#rating-players) · [Scouting signings](#scouting-signings) ·
[Playing out a match](#playing-out-a-match) · [Testing honestly](#testing-honestly) · [Data and software](#data-and-software)

## Predicting matches

### Poisson distribution
The chance of 0, 1, 2 or more of something that happens at random, when you know the average.
- **Used in** [strength.py](../united/strength.py): turns "United average 1.66 goals against Sunderland" into a chance for every score.
- **Why it matters:** it is the standard starting point for counts, such as goals, website visits, insurance claims or faults.

### Regression with a log link (Poisson regression)
Learning how several factors combine to change an average. "Log link" means the factors multiply, so the average never goes below zero.
- **Used in** [strength.py](../united/strength.py): goals = typical goals × home advantage × own attack × opponent's defensive weakness.
- **Why it matters:** it is a generalised linear model. These are quick, easy to explain, and often the baseline that complex models must beat.

### Dixon-Coles correction
A small fix for low scores, because the two teams' goals are not fully independent.
- **Used in** [strength.py](../united/strength.py) (`low_score_factor`): adjusts the chances of 0-0, 1-0, 0-1 and 1-1.
- **Why it matters:** it shows good practice: start simple, find where the model is wrong, and fix only that.

### Time weighting (half-life)
Older data counts for less. A half-life is how long it takes for its influence to halve.
- **Used in** [strength.py](../united/strength.py): a result loses half its weight every 240 days. [forecast.py](../united/forecast.py) does the same for player form, counted in matches.
- **Why it matters:** the world changes, which is called drift. Models of prices, demand or behaviour go stale without it.

### Shrinkage (regularisation)
Pulling estimates towards the average until there is enough evidence to move away from it.
- **Used in** [strength.py](../united/strength.py): keeps clubs with few matches near their division's average. In [forecast.py](../united/forecast.py) it does the same for new players.
- **Why it matters:** it is the main defence against overfitting, which means learning noise as if it were a pattern.

### Newton's method (optimisation)
Finding the best settings step by step, using the slope and curve of the error to choose each step.
- **Used in** [strength.py](../united/strength.py) (`fit`): finds the strengths that best explain about 5,100 results.
- **Why it matters:** training a model is optimisation. Gradient descent, used for neural networks, is a simpler relative.

## Simulating the season

### Monte Carlo simulation
Playing something out thousands of times with random chance, then counting what happened.
- **Used in** [season.py](../united/season.py): plays the remaining matches 20,000 times. Staying up in 81% of them means an 81% chance.
- **Why it matters:** it answers questions too tangled for a formula. It is common in finance, engineering and risk.

### Parameter uncertainty
Admitting that the model's own numbers are estimates, not facts.
- **Used in** [season.py](../united/season.py): each simulated season draws a slightly different, plausible set of team strengths.
- **Why it matters:** ignoring it makes predictions overconfident, which leads to bad decisions.

### Conditional probability
The chance of something, given that something else happened.
- **Used in** [season.py](../united/season.py) (`given`): survival if United win comes from only the simulated seasons where they win.
- **Why it matters:** nearly every prediction is conditional: the chance of a loan default given income, or of illness given a test.

### Bayesian updating
Changing what you believe when new evidence arrives, by an amount that depends on how surprising it is.
- **Used in** [season.py](../united/season.py) (`_strengths_given`): picking wins in the what-if tool also suggests United are better than thought, which lifts later matches.
- **Why it matters:** it is the formal way to learn from small amounts of data. Spam filters and medical testing rely on it.

## Rating players

### Percentiles and normal scores
A percentile says what share of others you beat. A normal score places that share on a bell curve.
- **Used in** [ratings.py](../united/ratings.py): ranks each appearance against the same season, position and playing time, then centres it on 6.5.
- **Why it matters:** raw numbers from different groups cannot be compared fairly. Putting them on one scale is a routine first step.

### Feature engineering
Turning raw data into inputs that help a model.
- **Used in** [forecast.py](../united/forecast.py) (`_features`): builds recent form, usual minutes, expected goals per 90 minutes, venue and opponent strength. [lineups.py](../united/lineups.py) (`roles`) reads a position label together with the formation, because the same label means different things.
- **Why it matters:** on tables of data, better inputs usually help more than a fancier model.

### Ridge regression
A weighted sum of the inputs, with a penalty that keeps the weights small.
- **Used in** [forecast.py](../united/forecast.py): predicts each player's rating before a match.
- **Why it matters:** it is a strong default for small or noisy data, and copes with inputs that overlap.

### Boosted trees
Many small decision trees built in turn, each fixing the mistakes of those before it.
- **Used in** [forecast.py](../united/forecast.py) (`_trees`): entered the contest and narrowly lost to ridge regression, so the app does not use it.
- **Why it matters:** it is often the best method for tables of data. Its defeat here shows why you test instead of assuming.

### Expected goals (xG)
How likely a chance was to be scored. A shot scored one time in ten is worth 0.10.
- **Used in** [forecast.py](../united/forecast.py): an input for player forecasts, and the reason shown for ratings, such as "scored from chances worth 0.05 goals".
- **Why it matters:** it separates skill from luck. The numbers are themselves the output of a classification model.

### Prediction interval
A range the real answer should fall in a stated share of the time.
- **Used in** [forecast.py](../united/forecast.py): the likely range on the Players page aims for 80%, and contained 79.7% of real ratings when tested.
- **Why it matters:** a single number hides how unsure it is. People making decisions need the range.

## Scouting signings

### Adjusted plus-minus
Working out what each player adds by comparing results when he is on the pitch with results when he is off it, allowing for everyone else playing.
- **Used in** [value.py](../united/value.py): tried on line-ups from Europe's big five leagues. It failed its test, so the app does not use it.
- **Why it matters:** it is a way to share out credit for a team result. The same problem appears in marketing, where several adverts lead to one sale.

### Sparse matrix
A huge table that is nearly all zeros, stored by keeping only the entries that are not zero.
- **Used in** [value.py](../united/value.py): each stretch of a match involves about 22 of the thousands of players, so nearly every column is zero.
- **Why it matters:** text search, recommendations and network data are all like this, and would not fit in memory otherwise.

### Collinearity
When two causes nearly always appear together, the data cannot tell which one did the work.
- **Used in** [value.py](../united/value.py): teammates who play every minute together get blurred credit. Shrinkage stops the guesses going wild.
- **Why it matters:** it makes a model's explanations unreliable even when its predictions are good.

### Prior from other data
Starting from an informed guess instead of from the average, then letting results adjust it.
- **Used in** [value.py](../united/value.py): goals, assists and shots gave each player's starting guess.
- **Why it matters:** it is the heart of Bayesian thinking, and helps most when each item has little data of its own.

### Conjugate gradients
Solving a very large set of equations by repeated small improvements, without ever writing out the full table.
- **Used in** [value.py](../united/value.py): finds thousands of player values at once in seconds.
- **Why it matters:** many large models can only be fitted this way.

### Sampling to measure uncertainty
Drawing many plausible answers and seeing how much they differ.
- **Used in** [value.py](../united/value.py): 64 draws show how unsure each player's value is.
- **Why it matters:** one number hides how much is known. A spread shows whether two options are really different.

### Percentile rank
The share of a group that someone beats. The 80th percentile means better than 80% of them.
- **Used in** [evidence.py](../united/evidence.py): compares a left-back's passing only with other left-backs' passing.
- **Why it matters:** it puts different measures on one easy scale, and one extreme value cannot distort it.

### Confounding
When a hidden cause makes two things move together, so one looks as if it causes the other.
- **Used in** [evidence.py](../united/evidence.py): clearances go with losing, because losing teams defend more, and better teams do not make more tackles. They are left out for that reason.
- **Why it matters:** it is the usual reason a pattern in data gives bad advice. More data does not fix it; clearer thinking or an experiment does.

## Playing out a match

### Empirical Bayes shrinkage
Pulling a number that rests on little data towards the group's average, by an amount the data itself decides. If clubs really differ a lot, trust the club's own number sooner; if most of the difference is luck, pull harder.
- **Used in** [styles.py](../united/styles.py) (`_pull`): seven matches under a new manager are blended with the league average, and the page shows a likely range.
- **Why it matters:** averages of small groups are the most extreme and the least reliable. This is the usual cure, for schools, hospitals and sales regions as much as for football.

### Turning text into data
Finding fixed patterns in written sentences and counting them.
- **Used in** [styles.py](../united/styles.py) (`shot_kind`): "with a cross following a corner" becomes a set-piece shot, so a team's style can be measured from match commentary.
- **Why it matters:** much of the world's data is text. When the wording is regular, simple rules are quick, free and easy to check, so try them before a language model.

### The assignment problem
Pairing two lists, such as players and positions, so that the total cost of all pairs is as small as possible.
- **Used in** [formations.py](../united/formations.py) (`arrange`): when you change shape, every player gets a place with the least upheaval for the whole team. The best place for one player may be needed more by another.
- **Why it matters:** it is a classic optimisation problem with a fast exact answer, used for drivers and riders, workers and shifts, and tracking objects in video.

### Sampling from a joint distribution
Drawing two or more linked numbers together, not one at a time.
- **Used in** [playout.py](../united/playout.py) (`play`): the simulated score is drawn from the same table of score chances that gives the win, draw and lose odds, so many simulated matches agree with the odds on the page.
- **Why it matters:** drawing linked things separately loses the link between them, and a simulation then contradicts its own model.

### Generative simulation
Building made-up examples step by step in the way real ones arise: first the score, then the shots, then who took them.
- **Used in** [playout.py](../united/playout.py): styles shape the kinds of chance, and players' records decide who gets them. The page always says the match is simulated.
- **Why it matters:** simulated data helps to explore "what if" and to test methods. It holds only what was put in, so it is not evidence about the real world.

### Capping an estimate (extrapolation)
Refusing to stretch a pattern beyond the range it was learned from.
- **Used in** [lab.py](../united/lab.py) (`LIMIT`): the effect of missing players was learned from ordinary absences, so ten strikers cannot make United brilliant.
- **Why it matters:** models give confident answers for inputs unlike anything they have seen. Many real failures come from this.

### Scoring rules and expected value
The best single guess depends on how guesses are rewarded, so choose the one with the highest average reward.
- **Used in** [calls.py](../united/calls.py) (`best_call`): with 3 points for an exact score and 1 for the result, the model's best call is not always its likeliest score, which is often 1–1.
- **Why it matters:** it separates predicting from deciding. A forecast becomes useful once you know what being wrong costs.

## Testing honestly

### Fair baseline
Giving the simple method the same care as the new one before comparing them.
- **Used in** [value.py](../united/value.py): the clubs-only rival got its own tuning. Without that, the player model looked better than it was.
- **Why it matters:** many claimed improvements vanish against a well-tuned simple method.

### Negative result
A careful test showing that an idea does not work.
- **Used in** [signing-accuracy.md](signing-accuracy.md): the rule was fixed before the test, player values failed it, and the page shows no points figures.
- **Why it matters:** reporting only successes fools everyone, including yourself. Deciding the rule first removes the temptation.

### Training, validation and test data
Learn on one part, choose settings on a second, and judge once on a third that was never touched.
- **Used in** [evaluate.py](../united/evaluate.py) and [forecast.py](../united/forecast.py): settings were chosen on older seasons and tested once on 2025/26.
- **Why it matters:** a model always looks good on data it has seen. This is the most important habit in machine learning.

### Data leakage
Letting information from the future, or from the answer, slip into the inputs.
- **Avoided in** [evaluate.py](../united/evaluate.py): each prediction uses only earlier matches. In [jobs.py](../united/jobs.py), predictions are locked before kick-off.
- **Why it matters:** it is a common reason a model shines in testing and fails in real use.

### Log loss
A score for probabilities. Being confident and wrong costs the most; lower is better.
- **Used in** [evaluate.py](../united/evaluate.py): on 2025/26 the model scored 1.039, bookmakers 1.015 and simple averages 1.085.
- **Why it matters:** accuracy only counts right and wrong. Log loss also checks whether 70% really means 70%, and most classifiers are trained on it.

### Mean absolute error
The average size of a miss, in the same units as the answer.
- **Used in** [forecast.py](../united/forecast.py): expected ratings miss by 0.775 points on average.
- **Why it matters:** it is the easiest error for anyone to understand, and one wild miss does not dominate it.

### Baseline
The simplest method that could work, used for comparison.
- **Used in** [evaluate.py](../united/evaluate.py) and [forecast.py](../united/forecast.py): the models are compared with "always guess the averages" and "always say 6.5".
- **Why it matters:** a score means nothing alone. Beating 6.5 by only 3% shows how unpredictable single matches are.

### Bootstrap and confidence intervals
Re-drawing the test data thousands of times to see how much a result could vary by luck.
- **Used in** [evaluate.py](../united/evaluate.py), [forecast.py](../united/forecast.py) and [availability.py](../united/availability.py): decides whether an improvement is real.
- **Why it matters:** it stops you from shipping changes that only got lucky. A/B tests answer the same question.

### Ablation
Testing a model with and without one ingredient to see whether that ingredient helps.
- **Used in** [evaluate.py](../united/evaluate.py) for team expected goals and [availability.py](../united/availability.py) for injuries. Neither clearly helped, so neither changes the odds.
- **Why it matters:** it keeps models small, and tells you what is doing the work.

## Data and software

### Data pipeline (ETL)
Collecting data on a schedule, cleaning it and storing it. ETL stands for extract, transform, load.
- **Used in** [jobs.py](../united/jobs.py): each source has its own timing, and one failing does not stop the rest.
- **Why it matters:** much of the work in real data projects is here, and models are only as good as what it delivers.

### Data validation
Checking data before trusting it.
- **Used in** [sources.py](../united/sources.py): rejects maintenance pages, unknown clubs and incomplete fixture lists, and keeps the last good data.
- **Why it matters:** bad data rarely causes a crash. It quietly gives wrong answers.

### Entity matching
Recognising that different names mean the same thing.
- **Used in** [domain.py](../united/domain.py) (`canonical`): matches each club's name across the different sources.
- **Why it matters:** combining sources is where much new insight comes from, and a wrong match corrupts everything after it.

### Database upsert
Add a row, or update it if it already exists.
- **Used in** [store.py](../united/store.py): the same match can be downloaded many times without being counted twice.
- **Why it matters:** it makes a job safe to repeat, so a failed one can simply run again.

### Web feeds (RSS)
A plain list of a site's newest stories, published for programs to read.
- **Used in** [news.py](../united/news.py): BBC Sport, The Guardian and Sky Sports are read this way every 15 minutes. Each is read separately, so one failing does not stop the rest.
- **Why it matters:** an official feed is steadier and more polite than copying a web page, whose layout can change any day.

### Caching and change detection
Keeping a result, and working it out again only when its inputs change.
- **Used in** [jobs.py](../united/jobs.py) (`_signature`): the season is simulated again only after a result, fixture or points deduction changes.
- **Why it matters:** training and simulation are slow. This keeps an app quick and cheap to run.

### Test-driven development
Writing a failing test first, then the code that makes it pass.
- **Used in** [tests/](../tests): the test for the page-reload bug makes sure it cannot return unnoticed.
- **Why it matters:** data code can be wrong without any error message, so tests are often the only warning.
