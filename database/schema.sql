-- SmartAttend AI Relational MySQL Schema
-- Engine: InnoDB, Charset: utf8mb4

CREATE DATABASE IF NOT EXISTS smartattend_ai
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE smartattend_ai;

-- 1. Users (Authentication & RBAC)
CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(80) NOT NULL,
    email VARCHAR(150) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('ADMIN', 'FACULTY', 'STUDENT') NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    last_login_at DATETIME NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_users_username (username),
    UNIQUE KEY uq_users_email (email),
    INDEX idx_users_role_active (role, is_active)
) ENGINE=InnoDB;

-- 2. Departments
CREATE TABLE IF NOT EXISTS departments (
    id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(20) NOT NULL,
    name VARCHAR(150) NOT NULL,
    description VARCHAR(255) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_departments_code (code),
    UNIQUE KEY uq_departments_name (name)
) ENGINE=InnoDB;

-- 3. Classes (Semesters & Sections per Department)
CREATE TABLE IF NOT EXISTS classes (
    id INT AUTO_INCREMENT PRIMARY KEY,
    department_id INT NOT NULL,
    semester TINYINT UNSIGNED NOT NULL,
    section VARCHAR(10) NOT NULL,
    academic_year VARCHAR(20) NOT NULL DEFAULT '2026-27',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_classes_dept_sem_sec_yr (department_id, semester, section, academic_year),
    INDEX idx_classes_sem (semester),
    CONSTRAINT fk_classes_department
        FOREIGN KEY (department_id) REFERENCES departments(id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 4. Faculty
CREATE TABLE IF NOT EXISTS faculty (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    employee_code VARCHAR(40) NOT NULL,
    department_id INT NOT NULL,
    designation VARCHAR(100) NOT NULL DEFAULT 'Assistant Professor',
    phone VARCHAR(20) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_faculty_user (user_id),
    UNIQUE KEY uq_faculty_emp_code (employee_code),
    INDEX idx_faculty_dept (department_id),
    CONSTRAINT fk_faculty_user
        FOREIGN KEY (user_id) REFERENCES users(id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_faculty_department
        FOREIGN KEY (department_id) REFERENCES departments(id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 5. Students
CREATE TABLE IF NOT EXISTS students (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    usn VARCHAR(30) NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    email VARCHAR(150) NOT NULL,
    phone VARCHAR(20) NOT NULL,
    department_id INT NOT NULL,
    class_id INT NOT NULL,
    semester TINYINT UNSIGNED NOT NULL,
    section VARCHAR(10) NOT NULL,
    profile_photo_path VARCHAR(255) NULL,
    biometric_consent TINYINT(1) NOT NULL DEFAULT 0,
    biometric_consent_at DATETIME NULL,
    face_enrolled TINYINT(1) NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_students_user (user_id),
    UNIQUE KEY uq_students_usn (usn),
    UNIQUE KEY uq_students_email (email),
    INDEX idx_students_dept_sem_sec (department_id, semester, section),
    INDEX idx_students_class (class_id),
    INDEX idx_students_enrolled (face_enrolled),
    CONSTRAINT fk_students_user
        FOREIGN KEY (user_id) REFERENCES users(id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_students_department
        FOREIGN KEY (department_id) REFERENCES departments(id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_students_class
        FOREIGN KEY (class_id) REFERENCES classes(id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 6. Subjects
CREATE TABLE IF NOT EXISTS subjects (
    id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(30) NOT NULL,
    name VARCHAR(150) NOT NULL,
    department_id INT NOT NULL,
    class_id INT NOT NULL,
    semester TINYINT UNSIGNED NOT NULL,
    faculty_id INT NULL,
    credits TINYINT UNSIGNED NOT NULL DEFAULT 4,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_subjects_code (code),
    INDEX idx_subjects_dept_sem (department_id, semester),
    INDEX idx_subjects_faculty (faculty_id),
    INDEX idx_subjects_class (class_id),
    CONSTRAINT fk_subjects_department
        FOREIGN KEY (department_id) REFERENCES departments(id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_subjects_class
        FOREIGN KEY (class_id) REFERENCES classes(id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_subjects_faculty
        FOREIGN KEY (faculty_id) REFERENCES faculty(id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 7. Student-Subject Enrollment
CREATE TABLE IF NOT EXISTS student_subjects (
    id INT AUTO_INCREMENT PRIMARY KEY,
    student_id INT NOT NULL,
    subject_id INT NOT NULL,
    enrolled_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_student_subject (student_id, subject_id),
    INDEX idx_ss_subject (subject_id),
    CONSTRAINT fk_ss_student
        FOREIGN KEY (student_id) REFERENCES students(id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_ss_subject
        FOREIGN KEY (subject_id) REFERENCES subjects(id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 8. Protected Biometric Face Embeddings (encrypted at rest, no raw sample images)
CREATE TABLE IF NOT EXISTS face_embeddings (
    id INT AUTO_INCREMENT PRIMARY KEY,
    student_id INT NOT NULL,
    usn VARCHAR(30) NOT NULL,
    encrypted_embedding LONGBLOB NOT NULL,
    embedding_dim SMALLINT UNSIGNED NOT NULL DEFAULT 512,
    model_name VARCHAR(80) NOT NULL DEFAULT 'insightface_buffalo_l',
    sample_index TINYINT UNSIGNED NOT NULL DEFAULT 1,
    quality_score FLOAT NOT NULL DEFAULT 0.0,
    liveness_score FLOAT NOT NULL DEFAULT 0.0,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_fe_student_active (student_id, is_active),
    INDEX idx_fe_usn (usn),
    CONSTRAINT fk_fe_student
        FOREIGN KEY (student_id) REFERENCES students(id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 9. Attendance Sessions
CREATE TABLE IF NOT EXISTS attendance_sessions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    session_code VARCHAR(40) NOT NULL,
    subject_id INT NOT NULL,
    faculty_id INT NOT NULL,
    class_id INT NOT NULL,
    session_date DATE NOT NULL,
    start_time DATETIME NOT NULL,
    end_time DATETIME NULL,
    status ENUM('ACTIVE', 'CLOSED') NOT NULL DEFAULT 'ACTIVE',
    notes VARCHAR(255) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_session_code (session_code),
    INDEX idx_as_date_status (session_date, status),
    INDEX idx_as_faculty_status (faculty_id, status),
    INDEX idx_as_subject_date (subject_id, session_date),
    CONSTRAINT fk_as_subject
        FOREIGN KEY (subject_id) REFERENCES subjects(id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_as_faculty
        FOREIGN KEY (faculty_id) REFERENCES faculty(id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_as_class
        FOREIGN KEY (class_id) REFERENCES classes(id)
        ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 10. Attendance Records (one entry per student per session enforced by UNIQUE constraint)
CREATE TABLE IF NOT EXISTS attendance (
    id INT AUTO_INCREMENT PRIMARY KEY,
    session_id INT NOT NULL,
    student_id INT NOT NULL,
    usn VARCHAR(30) NOT NULL,
    subject_id INT NOT NULL,
    faculty_id INT NOT NULL,
    attendance_date DATE NOT NULL,
    attendance_time TIME NOT NULL,
    status ENUM('PRESENT', 'ABSENT', 'LATE') NOT NULL DEFAULT 'PRESENT',
    marking_method ENUM('FACE_RECOGNITION', 'MANUAL') NOT NULL DEFAULT 'FACE_RECOGNITION',
    similarity_score FLOAT NULL,
    liveness_passed TINYINT(1) NOT NULL DEFAULT 0,
    modified_by_user_id INT NULL,
    modification_reason VARCHAR(255) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_attendance_student_session (session_id, student_id),
    INDEX idx_att_date_status (attendance_date, status),
    INDEX idx_att_student_subject (student_id, subject_id),
    INDEX idx_att_subject_date (subject_id, attendance_date),
    INDEX idx_att_usn (usn),
    CONSTRAINT fk_att_session
        FOREIGN KEY (session_id) REFERENCES attendance_sessions(id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_att_student
        FOREIGN KEY (student_id) REFERENCES students(id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_att_subject
        FOREIGN KEY (subject_id) REFERENCES subjects(id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_att_faculty
        FOREIGN KEY (faculty_id) REFERENCES faculty(id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_att_modifier
        FOREIGN KEY (modified_by_user_id) REFERENCES users(id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 11. Audit Logs (Manual corrections, biometric consent/deletion, security events)
CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    actor_user_id INT NULL,
    actor_role VARCHAR(20) NULL,
    action VARCHAR(80) NOT NULL,
    target_table VARCHAR(60) NOT NULL,
    target_id VARCHAR(60) NULL,
    old_value JSON NULL,
    new_value JSON NULL,
    reason VARCHAR(255) NULL,
    ip_address VARCHAR(45) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_audit_action_time (action, created_at),
    INDEX idx_audit_target (target_table, target_id),
    INDEX idx_audit_actor (actor_user_id),
    CONSTRAINT fk_audit_actor
        FOREIGN KEY (actor_user_id) REFERENCES users(id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;

-- 12. Configurable System Settings
CREATE TABLE IF NOT EXISTS system_settings (
    setting_key VARCHAR(80) PRIMARY KEY,
    setting_value VARCHAR(255) NOT NULL,
    description VARCHAR(255) NULL,
    updated_by_user_id INT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_settings_user
        FOREIGN KEY (updated_by_user_id) REFERENCES users(id)
        ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB;
