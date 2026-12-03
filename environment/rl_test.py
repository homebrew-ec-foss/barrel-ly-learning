import os
import random
import pygame
import sys
from feature_extraction import get_state, get_princess_features
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import csv
import torch
import torch.nn as nn
import math
pygame.init()
from model.actor_critic import ActorCritic

AUTOPLAY = True                 
MODEL_PATH = "../model/bc_policy.pt"     

STATE_DIM = 503
N_ACTIONS = 7

HOLD_FRAMES = 1 # experiment with this 


class BCPolicy(nn.Module):
    def __init__(self, input_dim=STATE_DIM, hidden=(256, 128), n_actions=N_ACTIONS, dropout=0.2):
        super().__init__()
        layers = []
        prev = input_dim
        for h in hidden:
            layers += [nn.Linear(prev, h), nn.ReLU(), nn.Dropout(dropout)]
            prev = h
        layers.append(nn.Linear(prev, n_actions))
        self.net = nn.Sequential(*layers)

    def forward(self, x):
        return self.net(x)


def action_to_keys(action):
    keys = {
        pygame.K_LEFT: False,
        pygame.K_RIGHT: False,
        pygame.K_UP: False,
        pygame.K_DOWN: False,
        pygame.K_SPACE: False,
    }
    if action == 0:      # left
        keys[pygame.K_LEFT] = True
        #print("left")
    elif action == 1:    # right
        keys[pygame.K_RIGHT] = True
        #print("right")
    elif action == 2:    # jump+left
        keys[pygame.K_LEFT] = True
        keys[pygame.K_SPACE] = True
        #print("leftjump")
    elif action == 3:    # jump+right
        keys[pygame.K_RIGHT] = True
        keys[pygame.K_SPACE] = True
        #print("rightjump")
    elif action == 4:    # up
        keys[pygame.K_UP] = True
        #print("up")
    elif action == 5:    # down
        keys[pygame.K_DOWN] = True
        #print("down") 
        # else still
    return keys

def invalid_actions(logits, on_ladder_ranged, on_bridge):
    masked = logits.clone()
    if not on_ladder_ranged:
        masked[0, 4] = -1e9   # up
        masked[0, 5] = -1e9   # down
    if not on_bridge:
        masked[0, 2] = -1e9   # jump+left
        masked[0, 3] = -1e9   # jump+right
    return masked


# init variables
W_WIDTH = 800
W_HEIGHT = 800
screen = pygame.display.set_mode((W_WIDTH, W_HEIGHT))
pygame.display.set_caption("Barrel-ly Learning" + (" [AUTOPLAY]" if AUTOPLAY else ""))
clock = pygame.time.Clock()
font = pygame.font.SysFont(None,30)

GRID_SIZE = 7
CELL_SIZE = 40
ENV_GRID = 20

sprites = [
    "assets/marion.png",
    "assets/mario.png",
    "assets/marioj.png",
    "assets/mariorev.png",
    "assets/marionrev.png",
    "assets/mariojrev.png",
    "assets/mariob.png",
    "assets/mariost.png",
    "assets/mariostrev.png",
    "assets/mariostend.png",
    "assets/mariostendrev.png",
    "assets/dk.png",
    "assets/dkb.png",
    "assets/phelp.png",
    "assets/plove.png",
    "assets/marioll.png",
    "assets/marioh.png",
    "assets/lotsofbarrels.png",
]

# constants
MOVE_SPEED = 200
CLIMB_SPEED = 150
GROUND_TOLERANCE = 4    # tolerance for standing on a bridge
LADDER_TOP_TOLERANCE = 100
LIVES = 3
MARIO_INITIAL = (50, 780)
GAME_OVER = 0
SCORE = 0
# Bridge

bridges = [
    pygame.Rect(50,780,750,20),
    pygame.Rect(0,680,750,20),
    pygame.Rect(50,580,750,20),
    pygame.Rect(0,480,750,20),
    pygame.Rect(50,380,750,20),
    pygame.Rect(0,280,750,20),
    pygame.Rect(120,180,100,20)
    
]

# Ladders
ladders = [
    pygame.Rect(700, 680, 20, 100),
    pygame.Rect(300, 580, 20, 100),
    pygame.Rect(500, 480, 20, 100),
    pygame.Rect(700, 380, 20, 100),
    pygame.Rect(200, 280, 20, 100),
    pygame.Rect(150,180,20, 100)
    
]

def canMarioClimb(ladders, rect):
    for ladder in ladders:
        ladder_center_x = ladder.centerx
        if abs(rect.centerx - ladder_center_x) <= 9:
            if ladder.top <= rect.bottom <= ladder.bottom :
                return True
    return False
def isOnBridge(bridges, mrect):
    probe = pygame.Rect(mrect.x, mrect.y, mrect.width, mrect.height + GROUND_TOLERANCE)
    return probe.collidelist(bridges) != -1

def show_end_screen(text, color):
    overlay = pygame.Surface((W_WIDTH, W_HEIGHT))
    overlay.set_alpha(180)
    overlay.fill((0, 0, 0))
    screen.blit(overlay, (0, 0))

    big_font = pygame.font.SysFont(None, 80)
    end_text = big_font.render(text, True, color)
    text_rect = end_text.get_rect(center=(W_WIDTH // 2, W_HEIGHT // 2))
    screen.blit(end_text, text_rect)

    score_surf = font.render(f"Final Score: {SCORE}", True, "white")
    score_rect = score_surf.get_rect(center=(W_WIDTH // 2, W_HEIGHT // 2 + 60))
    screen.blit(score_surf, score_rect)

class Mario:
    def __init__(self,x,y):
        self.right_walk = []
        self.left_walk = []
        self.index = 0
        self.counter = 0
        for num in range(0,2):
            img_right = pygame.transform.scale(pygame.image.load(sprites[num]).convert_alpha(), (20, 30))
            img_left = pygame.transform.flip(img_right,True, False )
            self.right_walk.append(img_right)
            self.left_walk.append(img_left)
        self.image = self.right_walk[self.index]
        self.jump_image = pygame.transform.scale(pygame.image.load(sprites[2]).convert_alpha(), (20, 30))
        self.rjump_image = pygame.transform.scale(pygame.image.load(sprites[5]).convert_alpha(), (20, 30))
        self.death_image = pygame.transform.scale(pygame.image.load(sprites[16]).convert_alpha(), (20, 30))
        self.rect = self.image.get_frect()
        self.rect.x = x
        self.rect.y = y
        self.width = self.image.get_width()
        self.height = self.image.get_height()
        self.vel_y = 0
        self.jumped = False
        self.direction = 0
        self.is_climbing = False
        
    def reset(self, x, y):
        self.rect.x = x
        self.rect.y = y
        self.vel_y = 0
        self.jumped = False
        self.direction = 0
        self.is_climbing = False
        self.index = 0
        self.counter = 0
        self.image = self.right_walk[self.index]

    def update(self, GAME_OVER, SCORE, all_barrels, action_override=None):
        walk_cooldown = 7
        dx = 0
        dy = 0
        if GAME_OVER == 0 :
            if action_override is not None:
                keys = action_to_keys(action_override)
            else:
                keys = pygame.key.get_pressed()
            on_ladder_ranged = canMarioClimb(ladders, self.rect) == True
            on_bridge = isOnBridge(bridges, self.rect)
            
            if not self.is_climbing:
                if (keys[pygame.K_UP] or keys[pygame.K_DOWN]) and on_ladder_ranged:
                    self.is_climbing = True
            else:
                if not on_ladder_ranged:
                    self.is_climbing = False

            if keys[pygame.K_SPACE] and self.jumped == False and self.is_climbing == False:
                if on_bridge == True:
                    self.vel_y = -10
                    self.jumped = True
                
            if keys[pygame.K_SPACE] == False:
                self.jumped = False

            if keys[pygame.K_LEFT] and self.is_climbing == False:
                dx -= 3 
                self.counter += 1
                self.direction = -1
            if keys[pygame.K_RIGHT] and self.is_climbing == False:
                dx += 3
                self.counter += 1
                self.direction = 1
            if keys[pygame.K_UP] and on_ladder_ranged == True:
                dy -= 1
                self.counter += 1
                self.direction = -1
            if keys[pygame.K_DOWN] and on_ladder_ranged == True:
                dy += 1
            if keys[pygame.K_LEFT] == False and keys[pygame.K_RIGHT] == False:
                self.counter = 0
                self.index = 0
                if self.direction == 1:
                    self.image = self.right_walk[self.index]
                if self.direction == -1:
                    self.image = self.left_walk[self.index]

            #animation
            if self.counter > walk_cooldown:
                self.counter = 0
                self.index += 1
                if self.index >= len(self.right_walk):
                    self.index = 0
                if self.direction == 1:
                    self.image = self.right_walk[self.index]
                if self.direction == -1:
                    self.image = self.left_walk[self.index]
            if self.jumped:
                if self.direction == 1:
                    self.image = self.jump_image
                elif self.direction == -1:
                    self.image = self.rjump_image
            

            # adding gravity
            if self.is_climbing == False and on_ladder_ranged == False:
                self.vel_y += 0.75
                if self.vel_y > 10:
                    self.vel_y = 10
                dy += self.vel_y
            
            # check for collisions
            if on_bridge == True and self.is_climbing == False :
                for bridge in bridges:
                    #y direction
                    if bridge.colliderect(self.rect.x, self.rect.y + dy, self.width, self.height):
                        #check if below block (jumping)
                        if self.vel_y < 0:
                            dy = bridge.bottom - self.rect.top
                        # check if collision on the block (falling)
                        elif self.vel_y >= 0:
                            dy = bridge.top - self.rect.bottom
                            self.vel_y = 0

            # check for collision with barrels
            if pygame.sprite.spritecollide(self, all_barrels, False):
                GAME_OVER = -1


            # update player coords  
            self.rect.x += dx
            self.rect.y += dy
            # border boundaries
            if self.rect.bottom > W_HEIGHT:
                self.rect.bottom = W_HEIGHT
                dy = 0
            if self.rect.left < 0:
                self.rect.left = 0
                dx = 0
            if self.rect.right > W_WIDTH:
                self.rect.right = W_WIDTH
                dx = 0

            #Scoring system
            for barrel in all_barrels:
                if (
                    self.jumped
                    and not barrel.scored
                    and abs(self.rect.centerx - barrel.rect.centerx) < 35
                    and self.rect.bottom < barrel.rect.top + 10
                ):
                    SCORE += 100
                    barrel.scored = True
                    print(
                    "BARREL SCORE +100",
                    "| Mario:", self.rect.center,
                    "| Barrel:", barrel.rect.center
                )
                            



        else:
            self.image = self.death_image
        #draw mario on screen
        screen.blit(self.image, self.rect)
        return GAME_OVER, SCORE

class Barrel(pygame.sprite.Sprite):
    def __init__(self, x, y):
        super().__init__()
        self.image = pygame.transform.scale(pygame.image.load("assets/barrel.jpg"), (20,20))
        self.image.set_colorkey("black")
        self.image = self.image.convert_alpha()
        self.rect = self.image.get_frect()
        self.rect.x = x
        self.rect.y = y
        self.gravity = 0
        self.move_speed = 200
        self.climb_speed = 150
        self.ladder_decision = None
        self.on_ladder = False

        self.scored = False
    
    def update(self):
        self.gravity = 2  # Simulate gravity for the barrel
        self.check_collision_with_ladders()
        if not self.on_ladder:
            self.check_collision_with_bridges()

    def check_collision_with_bridges(self):
        probe = pygame.Rect(self.rect.x, self.rect.y, self.rect.width, self.rect.height + GROUND_TOLERANCE)
        bridge_index = probe.collidelist(bridges)        
        if bridge_index == -1:
            self.rect.y += self.gravity  # Simulate gravity when not on a bridge
        else:
            self.rect.bottom = bridges[bridge_index].top
            if bridge_index%2 == 0:  # If on an even-indexed bridge, move left
                self.rect.x -= 2.5
            else:  # If on an odd-indexed bridge, move right
                self.rect.x += 2.5
            

    def check_collision_with_ladders(self):
        ladder_index = -1
        for i, ladder in enumerate(ladders):
            if canMarioClimb([ladder], self.rect):
                ladder_index = i
                break

        if ladder_index == -1:
            self.ladder_decision = None
            self.on_ladder = False
            return

        if self.ladder_decision is None:
            self.ladder_decision = ladder_index if random.random() < 0.5 else -1

        if self.ladder_decision == ladder_index:
            self.on_ladder = True
            self.rect.y += 1
            self.rect.x = ladders[ladder_index].x
            if self.rect.bottom >= ladders[ladder_index].bottom:
                self.on_ladder = False
                self.ladder_decision = None
        else:
            self.on_ladder = False
         
def get_action():
    keys = pygame.key.get_pressed()

    if keys[pygame.K_LEFT] and keys[pygame.K_SPACE]:
        return 2      

    elif keys[pygame.K_RIGHT] and keys[pygame.K_SPACE]:
        return 3      

    elif keys[pygame.K_LEFT]:
        return 0      

    elif keys[pygame.K_RIGHT]:
        return 1      

    elif keys[pygame.K_UP]:
        return 4      

    elif keys[pygame.K_DOWN]:
        return 5      

    return 6          # stand still

# Reward constants
TIME_PENALTY = -0.01

GOAL_PROGRESS_SCALE = 10.0
BRIDGE_PROGRESS_REWARD = 50.0
BARREL_CLEAR_REWARD = 100.0

WIN_REWARD = 1000.0

LIFE_LOSS_PENALTY = -250.0
TERMINAL_DEATH_PENALTY = -750.0


def get_bridge_level(mrect):
    #Return the index of the bridge Mario is currently standing on.
    #0 = lowest bridge
    #6 = highest bridge
    #-1 = not on bridge
    for level, bridge in enumerate(bridges):
        horizontally_on_bridge = (bridge.left <= mrect.centerx <= bridge.right)
        vertically_on_bridge = (abs(mrect.bottom - bridge.top) <= GROUND_TOLERANCE)

        if horizontally_on_bridge and vertically_on_bridge:
            return level

    return -1


def get_goal_distance(mario, princess_rect):
    
    dx = mario.rect.centerx - princess_rect.centerx
    dy = mario.rect.centery - princess_rect.centery

    distance = math.hypot(dx, dy)  # shortest distance bw mario and princess
    screen_diagonal = math.hypot(W_WIDTH, W_HEIGHT) # screen diagonal length

    return distance / screen_diagonal #normalized value


def get_reward(previous_score, current_score, previous_lives, current_lives, game_over, previous_goal_distance,
                current_goal_distance, previous_bridge_level, current_bridge_level, highest_bridge_level):

    reward = 0.0

    # Time penalty
    time_reward = TIME_PENALTY
    reward += time_reward

    # Progress toward princess
    distance_change = previous_goal_distance - current_goal_distance
    goal_progress_reward = (distance_change * GOAL_PROGRESS_SCALE)

    reward += goal_progress_reward

    # Reaching a new higher bridge
    bridge_progress_reward = 0.0
    updated_highest_bridge = highest_bridge_level

    if current_bridge_level > highest_bridge_level:
        levels_gained = current_bridge_level - highest_bridge_level

        bridge_progress_reward = (levels_gained * BRIDGE_PROGRESS_REWARD)

        reward += bridge_progress_reward
        updated_highest_bridge = current_bridge_level

    # Successful barrel jumps
    score_delta = max(0, current_score - previous_score)

    barrel_score = score_delta % 1000
    barrel_clears = barrel_score // 100

    barrel_reward = (barrel_clears * BARREL_CLEAR_REWARD)
    reward += barrel_reward

    # Beating the game (reaching princess)
    win_reward = 0.0

    if game_over == 1:
        win_reward = WIN_REWARD
        reward += win_reward

    # Losing a life
    life_loss_reward = 0.0

    if current_lives < previous_lives:
        life_loss_reward = LIFE_LOSS_PENALTY
        reward += life_loss_reward

    # Terminal death
    terminal_death_reward = 0.0

    if game_over == -2:
        terminal_death_reward = TERMINAL_DEATH_PENALTY
        reward += terminal_death_reward

    reward_components = {
        "time": time_reward,
        "goal_progress": goal_progress_reward,
        "bridge_progress": bridge_progress_reward,
        "barrel_clear": barrel_reward,
        "win": win_reward,
        "life_loss": life_loss_reward,
        "terminal_death": terminal_death_reward,
    }

    return (reward, updated_highest_bridge, reward_components)

# donkeykong
dk = pygame.transform.scale(pygame.image.load(sprites[11]), (60, 80))
dkb = pygame.transform.scale(pygame.image.load(sprites[12]), (60, 80))
dkbr = pygame.transform.flip(dkb,True, False )
lots_of_barrels = pygame.transform.scale(pygame.image.load(sprites[17]), (50, 80))
princess_help = pygame.transform.scale(pygame.image.load(sprites[13]), (45, 40))
princess_help.set_colorkey("black")
princess_love = pygame.transform.scale(pygame.image.load(sprites[14]), (45, 40))
princess_love.set_colorkey("black")
princess_rect = princess_help.get_frect(topleft = (130,140))
princess_image = princess_help
game_won = False
dk_throwing = False


mario = Mario(*MARIO_INITIAL)

all_barrels = pygame.sprite.Group()
highest_bridge_level = get_bridge_level(mario.rect)

SPAWN_BARREL_EVENT = pygame.USEREVENT + 1
pygame.time.set_timer(SPAWN_BARREL_EVENT, random.randint(2000, 5000)) 

#loading policy for autoplay
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
policy = None



if AUTOPLAY:
    policy = ActorCritic().to(device)
    policy.load_bc_weights(MODEL_PATH)
    critic_optimizer = torch.optim.Adam(
            policy.critic.parameters(),
            lr=1e-4
        )
    actor_optimizer = torch.optim.Adam( policy.actor.parameters(), lr=1e-5 )
    policy.eval()
    print(f"Actor-Critic mode: Loaded BC weights from {MODEL_PATH}.")
    

previous_score = SCORE
previous_lives = LIVES
autoplay_frame_count = 0

held_action = 0
held_log_prob = None

episode_reward = 0
episode_number = 1

initial_lives = LIVES
episode_logged = False

running = True
while running:
    lives_text=font.render(f"Lives: {LIVES}", True, "white")
    
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            pygame.quit()
            exit()
        
        if event.type == SPAWN_BARREL_EVENT:
            new_barrel = Barrel(100,280)  # Spawn barrel at a fixed position (100, 100)
            all_barrels.add(new_barrel)

            pygame.time.set_timer(SPAWN_BARREL_EVENT,random.randint(2000, 5000))
            dk_throwing = True
        if event.type != SPAWN_BARREL_EVENT:
            dk_throwing = False
    

    # Draw everything
    screen.fill((20, 20, 20))
    

    for bridge_rect in bridges:
        pygame.draw.rect(screen, (255,0,0), bridge_rect)

    for ladder in ladders:
        pygame.draw.rect(screen, (139, 69, 19), ladder)

    
    screen.blit(princess_image, princess_rect)

    if dk_throwing:
        screen.blit(dkb, (50, 200))
    else:
        screen.blit(dk, (50, 200))
    screen.blit(lots_of_barrels, (5, 200))

    state = get_state(mario, all_barrels, ladders,screen, CELL_SIZE, GRID_SIZE, ENV_GRID)

    pdx, pdy = get_princess_features(mario, princess_rect, W_WIDTH,W_HEIGHT)

    state.extend([int(mario.is_climbing), int(canMarioClimb(ladders,mario.rect)), pdx, pdy, mario.direction])

    current_state = state.copy()
    previous_score = SCORE
    previous_lives = LIVES

    previous_goal_distance = get_goal_distance(mario, princess_rect)

    previous_bridge_level = get_bridge_level(mario.rect)


    # deciding action: model or user
    if AUTOPLAY:
        on_ladder_ranged = canMarioClimb(ladders, mario.rect)
        on_bridge = isOnBridge(bridges, mario.rect)
        if autoplay_frame_count % HOLD_FRAMES == 0:
                state_t = torch.tensor(state, dtype=torch.float32, device=device).unsqueeze(0)
                logits, state_value = policy(state_t)

                logits = invalid_actions(logits, on_ladder_ranged, on_bridge)

                probabilities = torch.softmax(logits, dim=-1)
                distribution = torch.distributions.Categorical(probabilities)

                action_tensor = distribution.sample()
                held_action = action_tensor.item()

                held_log_prob = distribution.log_prob(action_tensor)

        autoplay_frame_count += 1
        action = held_action
    else:
        action = get_action()


    if GAME_OVER in (0, -1):
            GAME_OVER, SCORE = mario.update(GAME_OVER, SCORE, all_barrels,action_override=action if AUTOPLAY else None)
            if GAME_OVER == 0:
                all_barrels.update()
            all_barrels.draw(screen)

               

            if not game_won and GAME_OVER == 0 and mario.rect.colliderect(princess_rect):
                princess_image = princess_love
                game_won = True
                SCORE += 1000
                GAME_OVER = 1

            if GAME_OVER == -1:
                LIVES -= 1
                if LIVES <= 0:
                    GAME_OVER = -2       # terminal gameover state
                else:
                    mario.reset(*MARIO_INITIAL)
                    all_barrels.empty()
                    pygame.time.set_timer(SPAWN_BARREL_EVENT, random.randint(2000, 5000))
                    GAME_OVER = 0



    # Calculate the state after taking the action
    next_state = get_state(mario, all_barrels, ladders, screen, CELL_SIZE, GRID_SIZE, ENV_GRID)

    pdx, pdy = get_princess_features(
        mario,
        princess_rect,
        W_WIDTH,
        W_HEIGHT
    )

    next_state.extend([
        int(mario.is_climbing),
        int(canMarioClimb(ladders, mario.rect)),
        pdx,
        pdy,
        mario.direction
    ])

    current_goal_distance = get_goal_distance(mario, princess_rect)
    current_bridge_level = get_bridge_level(mario.rect)

    reward, highest_bridge_level, reward_components = get_reward(previous_score, SCORE, previous_lives, LIVES, GAME_OVER,
            previous_goal_distance, current_goal_distance, previous_bridge_level, current_bridge_level, highest_bridge_level)

    episode_reward += reward

    
    done = GAME_OVER in (1, -2)

    if done and not episode_logged:
        lives_lost = initial_lives - LIVES
        print(
        f"Episode {episode_number} | "
        f"Reward: {episode_reward} | "
        f"Score: {SCORE} | "
        f"Lives lost: {lives_lost} | "
        f"Won: {GAME_OVER == 1}"
    )

        episode_logged = True
    gamma = 0.99

    current_state_t = torch.tensor(current_state, dtype=torch.float32, device=device).unsqueeze(0)

    next_state_t = torch.tensor(next_state, dtype=torch.float32, device=device).unsqueeze(0)

    _, current_value = policy(current_state_t)

    with torch.no_grad():
        _, next_value = policy(next_state_t)

        if done:
            td_target = torch.tensor(
                [[reward]],
                dtype=torch.float32,
                device=device
            )
        else:
            td_target = reward + gamma * next_value

        td_error = td_target - current_value

    # Critic tries to make V(s) closer to the TD target 
    critic_loss = (td_target - current_value).pow(2).mean()

    # Update Critic 
    critic_optimizer.zero_grad() 
     
    critic_loss.backward() 
    critic_optimizer.step()

    #before = policy.actor.weight.detach().clone()

    actor_loss = -held_log_prob * td_error.detach()

    actor_optimizer.zero_grad()
    actor_loss.backward()
    actor_optimizer.step()

    #after = policy.actor.weight.detach().clone()


    #weight_change = torch.norm(after - before).item()

    #print("Total Actor weight change:", weight_change)
    
    if autoplay_frame_count % 60 == 0:
        """ print(
            "Action:", action,
            "Reward:", reward,
            "V(s):", current_value.item(),
            "V(s'):", next_value.item(),
            "TD error:", td_error.item(),
            "Done:", done
        )"""
        """print(
            "Action:",
            held_action,
            "| Log prob:",
            held_log_prob.item()
        )
        print("Requires grad:", held_log_prob.requires_grad)
        """
    if GAME_OVER == -2:
            show_end_screen("GAME OVER", "red")
    elif GAME_OVER == 1:
            show_end_screen("YOU WIN!", "gold")
    else:
            screen.blit(lives_text, (700, 10))
            score_text = font.render(f"Score: {SCORE}", True, "white")
            screen.blit(score_text, (10, 10))

    clock.tick(60)
    pygame.display.update()